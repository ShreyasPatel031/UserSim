# 03:45 hybrid: out-of-sample check of the slots-6-10 ridge (12 days Nov 2-13, 03:00 recorder read, top 10)

Days: 22. Hidden rank alone 84.1; slots 6-10 by the 00:05 prior 70.9; LODO hybrid (alpha chosen inside each fold from [0.3, 1.0, 3.0, 10.0, 30.0]) 84.1; L2O hybrid (alpha 3, all 66 pairs) 83.9.
LODO hybrid - hidden: +0.0 [-2.3, +2.3]; L2O hybrid - hidden: -0.2 [-2.3, +2.1]; slots6-by-prior - hidden: -13.2 [-18.2, -8.6]; LODO hybrid - slots6-by-prior: +13.2 [+9.5, +16.8].
Permutation (slots-6+ labels shuffled within day, LODO refit, 200 draws): observed gain +0.00, permutation mean -0.36, 95th pct +0.00, one-sided p = 0.373.
Alphas chosen per fold: [0.3] ([0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3]).
Per day (hidden / LODO / L2O / prior): 11-16 80/80/80/70; 11-17 100/90/90/80; 11-18 80/80/80/70; 11-19 90/90/90/70; 11-20 100/90/90/70; 11-21 80/80/80/70; 11-22 90/90/90/70; 11-23 80/80/80/80; 11-24 70/80/80/70; 11-25 90/80/80/50; 11-26 90/90/90/60; 11-27 80/80/76/60; 11-28 80/90/90/80; 11-29 90/90/90/70; 11-30 80/80/80/80; 12-01 60/60/60/60; 12-02 80/90/90/80; 12-03 90/90/90/70; 12-04 80/80/80/70; 12-05 90/90/90/90; 12-06 90/90/90/70; 12-07 80/80/80/70
