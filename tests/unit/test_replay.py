import pandas as pd

from pipeline.features import LABEL
from replayer.replay import MIMIC, apply_scenario
from tests.unit.conftest import sample_row


def frame():
    df = pd.DataFrame([sample_row(i) for i in range(200)])
    df[LABEL] = [1 if i % 10 == 0 else 0 for i in range(200)]
    return df


def test_none_keeps_data():
    df = frame()
    pd.testing.assert_frame_equal(apply_scenario(df, "none"), df)


def test_harmless_changes_only_session_length():
    df = frame()
    out = apply_scenario(df, "harmless")
    assert (out["session_length_in_minutes"] != df["session_length_in_minutes"]).all()
    pd.testing.assert_frame_equal(
        out.drop(columns="session_length_in_minutes"), df.drop(columns="session_length_in_minutes")
    )


def test_harmful_changes_only_fraud_rows():
    df = frame()
    out = apply_scenario(df, "harmful")
    legit = df[LABEL] == 0
    pd.testing.assert_frame_equal(out[legit], df[legit])
    assert (out.loc[~legit, "source"] == "TELEAPP").mean() > 0.4
    assert set(MIMIC) <= set(df.columns)
