# 03:45 hybrid: out-of-sample check of the slots-6-10 ridge (12 days Nov 2-13, 03:00 recorder read, top 10)

Days: 18. Hidden rank alone 74.4; slots 6-10 by the 00:05 prior 61.7; LODO hybrid (alpha chosen inside each fold from [0.3, 1.0, 3.0, 10.0, 30.0]) 73.9; L2O hybrid (alpha 3, all 66 pairs) 73.9.
LODO hybrid - hidden: -0.6 [-2.8, +1.7]; L2O hybrid - hidden: -0.6 [-2.8, +1.7]; slots6-by-prior - hidden: -12.8 [-18.9, -7.2]; LODO hybrid - slots6-by-prior: +12.2 [+7.8, +16.7].
Permutation (slots-6+ labels shuffled within day, LODO refit, 200 draws): observed gain -0.56, permutation mean -0.67, 95th pct +0.00, one-sided p = 0.652.
Alphas chosen per fold: [0.3] ([0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3]).
Per day (hidden / LODO / L2O / prior): 11-16 80/80/80/70; 11-17 100/90/90/80; 11-18 80/80/80/70; 11-19 90/90/90/70; 11-20 100/90/90/70; 11-21 80/80/80/70; 11-22 90/90/90/70; 11-23 80/80/80/80; 11-24 70/80/80/70; 11-25 90/80/80/50; 11-26 90/90/90/60; 11-27 80/80/80/60; 11-28 80/90/90/80; 11-29 90/90/90/70; 11-30 80/80/80/80; 12-01 60/60/60/60; 12-02 0/0/0/0; 12-03 0/0/0/0
