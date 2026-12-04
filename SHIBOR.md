# SHIBOR on the ATF chart

The ATF accepts onshore CNY SHIBOR fixings for 1M, 3M, 6M and 12M. Do not
substitute offshore CNH funding rates or use the benchmark as the all-in cost
of a financing. SHIBOR and EURIBOR are forward-looking term fixings. The
existing SOFR and SARON lines compound historical overnight rates.

The GitHub repository and AWS site are public. Do not commit SHIBOR market
data here or publish the feed on the public host without confirming the
appropriate rights. See [CFETS terms](https://www.chinamoney.com.cn/english/homflkdcm/)
and the [CFETS benchmark page](https://www.chinamoney.com.cn/english/bmkshb/).
No data is bundled and the existing GitHub refresh stays independent.

For permitted local use, convert a licensed CFETS XLSX export:
```sh
python3 scripts/shibor.py licensed-export*.xlsx --output /some/private/path/shibor.json
```
In the ATF page, expand **SHIBOR (RMB / CNY) data** and select that file.
The browser reads the file locally without uploading it. The format is
`[[date,1M,3M,6M,12M],…]`: ISO dates and annual percentage rates, not
decimals or basis points. Chinese publication dates are used as supplied;
there is no last-value carry or change to the other benchmarks' calendars.

For a permitted automated feed, use an authenticated ATF deployment with an
equally protected sibling `shibor.json`, or obtain public redistribution
rights before deploying the feed publicly. Configure the official/licensed
export job to check at 07:00 and 17:00 America/Sao_Paulo, keep the last
successful file on error, and alert on missing or stale publications. The
page does not depend on the feed to load or refresh the existing series.
