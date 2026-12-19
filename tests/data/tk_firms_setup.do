* Table Kit demo data: labels for tk_firms.csv (synthetic numbers). Used by the tests, the Mock recordings
* and the screenshots. Expects the CSV to be loaded (import delimited ..., clear asdouble).
label variable firm "Firm"
label variable year "Year"
label variable industry "Industry"
label variable soe "SOE"
label variable treat "Treat"
label variable post "Post"
label variable resilience "Resilience"
label variable slack "Slack"
label variable size "Size"
label variable lev "Leverage"
label variable roa "ROA"
label variable kz "KZ"
label define tk_soe 0 "Non-SOE" 1 "SOE"
label values soe tk_soe
label define tk_treat 0 "Control" 1 "Treated"
label values treat tk_treat
xtset firm year
