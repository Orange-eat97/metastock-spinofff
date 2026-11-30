from backtest.compatibility import spike,run

def test_spike():
    spike()

def test_future_price_does_not_change_earlier_equity():
    a=run([("10","10"),("10","11"),("11","11")],[True,False,False],[False]*3)
    b=run([("10","10"),("10","11"),("80","80")],[True,False,False],[False]*3)
    assert a.equity[:2]==b.equity[:2]
    assert a.fills==b.fills
