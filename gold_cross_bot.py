//@version=6
indicator("9/20 EMA Cross (30M)", overlay = true)
e9  = ta.ema(close, 9)
e20 = ta.ema(close, 20)
sell = ta.crossunder(e9, e20) and barstate.isconfirmed
buy  = ta.crossover(e9, e20) and barstate.isconfirmed
plot(e9, "EMA 9", color = color.gray, linewidth = 2)
plot(e20, "EMA 20", color = color.yellow, linewidth = 2)
plotshape(sell, "Sell", shape.labeldown, location.abovebar, color.red, text = "SELL", textcolor = color.white)
plotshape(buy, "Buy", shape.labelup, location.belowbar, color.green, text = "BUY", textcolor = color.white)
