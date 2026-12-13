# Raw and joint surface comparison

Raw SVI fits each expiry independently. Joint SSVI represents the ATM
total variance term structure with positive monotone knots, and shares
skew and curvature across expiries. In the joint model, those restrictions
keep the fitted model within the paper's sufficient static no-arbitrage
conditions. The raw fit remains useful for diagnosing where the observed
cross-section asks for incompatible maturity behavior.
[Gatheral and Jacquier](https://arxiv.org/abs/1204.0646)

The implementation uses the power-law shape with square-root saturation
in total variance, weighted isotonic projection for the initial ATM
curve, and bounded Huber coordinate adjustment. Linear interpolation in
ATM total variance preserves monotonicity between observed expiries.
For observed maturities both models fit the same four-of-five training
strike pattern. Reported RMSE uses the fifth strikes, reserved before
fit. The study adds three historical sessions to the three already
examined in the original pilot. The [comparison plan](calibration-plan.md)
defines the split and scope.

| SPXW session | Held-aside strikes | Raw IV RMSE | Joint IV RMSE |
|---|---:|---:|---:|
| 2022-07-15 | 436 | 0.65 vol pts | 1.19 vol pts |
| 2022-08-26 | 438 | 0.56 vol pts | 0.59 vol pts |
| 2022-09-16 | 526 | 0.45 vol pts | 0.79 vol pts |
| 2022-10-14 | 512 | 0.55 vol pts | 0.80 vol pts |
| 2022-11-10 | 514 | 0.54 vol pts | 0.93 vol pts |
| 2022-12-16 | 587 | 0.65 vol pts | 0.87 vol pts |

Across 3,013 held-aside strikes, the joint model has higher IV RMSE on every
session. Its density and calendar grids pass on all six. A second audit
calculates normalized calls on 91 strikes per observed or interpolated
maturity. Call bounds, slopes, convexity and calendar ordering also pass
on every audited session. These are pricing model diagnostics with the
same forward and rate assumptions as the initial SPXW fit. Market quotes,
execution rules, and the strategy holdout remain independent of the
choice of display model.
[HistoricalData.net source](https://historicaldata.net/options.html)

Choose Joint SSVI in the workbench to explore the synthetic curves. The
Historical research tab shows the comparative measurements. Reproduce the
full stage with a normalized licensed sample locally.

```sh
python3 -m volab surface --history build/history.json --date 2022-10-14 --root SPXW --model joint
python3 -m volab.calibration_study build/history.json --out build/calibration-pilot.json
```

The [public evidence](evidence/calibration-pilot.json) contains only aggregate
diagnostics. Raw archive quotes and full historical fitted surfaces stay local.
