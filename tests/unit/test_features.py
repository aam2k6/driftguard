import pytest

from pipeline.features import CATEGORIES, FEATURES, to_frame
from tests.unit.conftest import sample_row


def test_frame_has_fixed_column_order_and_categories():
    df = to_frame([sample_row()])
    assert list(df.columns) == FEATURES
    for col, cats in CATEGORIES.items():
        assert list(df[col].cat.categories) == cats


def test_unknown_category_becomes_missing_instead_of_failing():
    row = sample_row()
    row["device_os"] = "plan9"
    assert to_frame([row])["device_os"].isna().all()


def test_missing_feature_is_rejected():
    row = sample_row()
    del row["income"]
    with pytest.raises(ValueError, match="income"):
        to_frame([row])
