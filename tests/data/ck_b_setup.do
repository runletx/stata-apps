* Chart Kit B batch demo additions to tk_firms.csv (synthetic numbers, made up for the demos and tests):
*   - mediation: size -> dig (digital transformation) -> inno (innovation) -> perf (performance)
*   - two latent constructs measured by three items each (culture q1-q3, performance p1-p3) and a stored sem
*     (sem1) and gsem (gsem1) model for the path diagrams
*   - firm-level survival (dur, event; one row per firm, year 2015) set with stset for the Kaplan-Meier curve
*   - a small network edge list (ego, alter, tie) in the first 150 rows (string node names; empty elsewhere)
*   - region (3 groups) for the pie chart, heatmaps and facets
* Deterministic: fixed seed, so every run gives the same data. Expects tk_firms.csv loaded, tk_firms_setup.do and
* ck_setup.do run (the stored models m1-m3 stay as they are).
set seed 20261213
sort firm year
generate byte region = 1 + mod(firm, 3)
label define ck_region 1 "East" 2 "Central" 3 "West"
label values region ck_region
label variable region "Region"
generate double dig = 0.45*(size - 22.6) + 0.20*soe + rnormal(0, 0.5)
generate double inno = 0.35*dig + 0.15*(size - 22.6) + rnormal(0, 0.5)
generate double perf = 0.40*dig + 0.30*inno + 0.10*(size - 22.6) + rnormal(0, 0.6)
label variable dig "Digitalization"
label variable inno "Innovation"
label variable perf "Performance"
generate double culture_ = rnormal()
generate double q1 = 0.8*culture_ + rnormal(0, 0.6)
generate double q2 = 0.7*culture_ + rnormal(0, 0.6)
generate double q3 = 0.6*culture_ + rnormal(0, 0.7)
generate double perf_ = 0.5*culture_ + 0.25*dig + rnormal(0, 0.8)
generate double p1 = 0.9*perf_ + rnormal(0, 0.5)
generate double p2 = 0.8*perf_ + rnormal(0, 0.5)
generate double p3 = 0.7*perf_ + rnormal(0, 0.6)
drop culture_ perf_
foreach v in q1 q2 q3 {
    label variable `v' "Culture item `=substr("`v'", 2, 1)'"
}
foreach v in p1 p2 p3 {
    label variable `v' "Performance item `=substr("`v'", 2, 1)'"
}
* survival: years until a (made-up) distress event, censored at 8 years; one row per firm (year 2015)
generate double dur = ceil(-ln(runiform())*(6 + 4*soe)*10)/10 if year == 2015
generate byte event = dur <= 8 if year == 2015
replace dur = 8 if dur > 8 & year == 2015
label variable dur "Years to event"
label variable event "Event"
stset dur, failure(event) if(year == 2015)
* network: 150 ties among 30 firms (string names), with a weight
generate str3 ego = ""
generate str3 alter = ""
generate double tie = .
forvalues i = 1/150 {
    local a = 1 + mod(`i' * 7, 30)
    local b = 1 + mod(`i' * 11 + floor(`i' / 30), 30)
    if `a' == `b' local b = 1 + mod(`b', 30)
    quietly replace ego = "F" + string(`a', "%02.0f") in `i'
    quietly replace alter = "F" + string(`b', "%02.0f") in `i'
    quietly replace tie = 1 + mod(`i', 4) in `i'
}
label variable ego "From firm"
label variable alter "To firm"
label variable tie "Tie strength"
* stored structural models (read by the path diagram; the panel never fits them)
quietly sem (Culture -> q1 q2 q3) (Perf -> p1 p2 p3) (Perf <- Culture dig)
estimates store sem1
quietly gsem (dig <- size) (perf <- dig size)
estimates store gsem1
estimates restore m3
* interval band demo (rows 1-16): a yearly estimate with lower / upper bounds for two groups; the bounds of
* group 1 in 2018 are missing on purpose (the band must break there, not bridge the gap)
generate double bt = 2014 + mod(_n - 1, 8) + 1 in 1/16
generate byte bg = (_n > 8) in 1/16
label define ck_bg 0 "Group A" 1 "Group B"
label values bg ck_bg
generate double bm = 0.02*(bt - 2015) + 0.05*bg + 0.01*sin(_n) in 1/16
generate double blo = bm - 0.03 - 0.004*(bt - 2015) in 1/16
generate double bhi = bm + 0.03 + 0.004*(bt - 2015) in 1/16
replace blo = . if _n == 12
replace bhi = . if _n == 12
label variable bt "Year (band demo)"
label variable bg "Group (band demo)"
label variable bm "Estimate"
label variable blo "Lower bound"
label variable bhi "Upper bound"
