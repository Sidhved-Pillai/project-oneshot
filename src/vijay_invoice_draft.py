"""Durable, versioned Vijay invoice drafts using the existing app storage."""
import json
from uuid import uuid4

from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from .request_store import request_attachments, workbook_drafts


_OWNER_KEY = 'Vijay:invoice-review'
_ATTACHMENT_KEY = 'vijay-invoice-review-draft'
_CONDITION = workbook_drafts.c.owner == _OWNER_KEY
_FILE_CONDITION = request_attachments.c.batch_id == _ATTACHMENT_KEY


class DraftChanged(ValueError):
    def __init__(self):
        super().__init__('This draft changed in another session. Refresh to load the latest saved draft.')


def load_invoice_draft(store):
    with store.engine.connect() as conn:
        rows = conn.execute(select(
            workbook_drafts.c.version, workbook_drafts.c.payload.label('draft'),
            request_attachments.c.filename, request_attachments.c.mime_type,
            request_attachments.c.payload.label('file_data'),
        ).select_from(workbook_drafts.outerjoin(request_attachments, _FILE_CONDITION))
            .where(_CONDITION).order_by(request_attachments.c.id)).mappings().all()
    if not rows:
        return None
    data = json.loads(rows[0]['draft'])
    metadata = data.pop('files')
    if len(rows) != len(metadata) or any(row['file_data'] is None for row in rows):
        raise ValueError('The saved invoice draft could not be loaded.')
    data['files'] = [{**info, 'filename': row['filename'], 'mime_type': row['mime_type'],
                      'data': bytes(row['file_data'])} for info, row in zip(metadata, rows)]
    data['items'] = [{**item, 'file': data['files'][index]} for index, item in enumerate(data['items'])]
    data['draft_version'] = rows[0]['version']
    return data


def checkpoint_invoice_draft(store, batch, items):
    """Write file bytes only once. Advance the version for review and OCR updates."""
    expected = batch.get('draft_version')
    version = uuid4().hex
    files = batch['files']
    payload = json.dumps({
        'id': batch['id'], 'duplicate_names': batch['duplicate_names'],
        'files': [{'document_id': file.get('document_id')} for file in files],
        'items': [{key: item[key] for key in ('cells', 'error') if key in item} for item in items],
    }, allow_nan=False)
    try:
        with store.engine.begin() as conn:
            if expected is None:
                conn.execute(insert(workbook_drafts).values(owner=_OWNER_KEY, version=version, payload=payload))
                conn.execute(insert(request_attachments), [
                    {'batch_id': _ATTACHMENT_KEY, 'filename': file['filename'][:255],
                     'mime_type': file['mime_type'], 'payload': file['data']} for file in files
                ])
            else:
                result = conn.execute(update(workbook_drafts)
                                      .where(_CONDITION, workbook_drafts.c.version == expected)
                                      .values(version=version, payload=payload))
                if result.rowcount != 1:
                    raise DraftChanged()
    except IntegrityError as exc:
        if expected is None:
            raise DraftChanged() from exc
        raise
    batch.update(draft_version=version, items=items)


def clear_invoice_draft(conn, expected):
    result = conn.execute(delete(workbook_drafts).where(_CONDITION, workbook_drafts.c.version == expected))
    if result.rowcount != 1:
        raise DraftChanged()
    conn.execute(delete(request_attachments).where(_FILE_CONDITION))
