from ledger import round_money


def test_round_half_up():
    assert round_money(2.675) == 2.68
    assert round_money(0.125) == 0.13
    assert round_money(-0.125) == -0.13
    assert round_money(1.004) == 1.0
