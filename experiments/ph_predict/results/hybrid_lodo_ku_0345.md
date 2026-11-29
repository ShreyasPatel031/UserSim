# 03:45 hybrid: out-of-sample check of the slots-6-10 ridge (12 days Nov 2-13, 03:00 recorder read, top 10)

Days: 13. Hidden rank alone 85.4; slots 6-10 by the 00:05 prior 69.2; LODO hybrid (alpha chosen inside each fold from [0.3, 1.0, 3.0, 10.0, 30.0]) 84.6; L2O hybrid (alpha 3, all 66 pairs) 84.6.
LODO hybrid - hidden: -0.8 [-3.8, +2.3]; L2O hybrid - hidden: -0.8 [-4.0, +2.3]; slots6-by-prior - hidden: -16.2 [-23.1, -10.0]; LODO hybrid - slots6-by-prior: +15.4 [+10.8, +20.0].
Permutation (slots-6+ labels shuffled within day, LODO refit, 200 draws): observed gain -0.77, permutation mean -1.41, 95th pct +0.00, one-sided p = 0.507.
Alphas chosen per fold: [0.3] ([0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3]).
Per day (hidden / LODO / L2O / prior): 11-16 80/80/80/70; 11-17 100/90/90/80; 11-18 80/80/80/70; 11-19 90/90/90/70; 11-20 100/90/89/70; 11-21 80/80/80/70; 11-22 90/90/90/70; 11-23 80/80/80/80; 11-24 70/80/80/70; 11-25 90/80/80/50; 11-26 90/90/90/60; 11-27 80/80/80/60; 11-28 80/90/90/80
