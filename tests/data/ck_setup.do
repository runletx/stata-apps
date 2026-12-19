* Chart Kit demo additions to tk_firms.csv (synthetic numbers): an inverted-U outcome for the fitted-curve demos
* (deterministic: no random numbers, so every run gives the same data) and three stored models for the
* coefficient plot. Expects tk_firms.csv loaded and tk_firms_setup.do run.
generate double margin = 0.9*(size - 22.6) - 0.35*(size - 22.6)^2 + 0.6*sin(_n*12.9898)
label variable margin "Operating margin"
quietly regress resilience size lev, vce(cluster firm)
estimates store m1
quietly regress resilience size lev roa slack, vce(cluster firm)
estimates store m2
quietly reghdfe resilience size lev roa slack, absorb(firm year) vce(cluster firm)
estimates store m3
