from src.row_cache_digest import row_cache_digest
from decimal import Decimal
import datetime as dt


def test_cache_digest_changes_for_bank_lr_metadata_order_and_amount():
    a = [{'id': 1, 'rtgs_data': '{"BNF_NAME":"Test"}', 'dtr_data': '{"LR Status":"Pending"}',
          'amount': Decimal('5.00'), 'trip_date': dt.date(2026, 12, 29)}, {'id': 2}]
    same = [dict(row) for row in a]
    assert row_cache_digest(a) == row_cache_digest(same)
    for change in ({'rtgs_data':'{"BNF_NAME":"Other"}'}, {'dtr_data':'{"LR Status":"Received"}'},
                   {'amount':Decimal('6.00')}, {'trip_date':dt.date(2026,12,30)}):
        assert row_cache_digest(a) != row_cache_digest([{**a[0],**change},a[1]])
    assert row_cache_digest(a) != row_cache_digest(list(reversed(a)))
    assert row_cache_digest(a) != row_cache_digest(a[:1])
