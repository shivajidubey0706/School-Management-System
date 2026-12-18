# Demo data

`manage.py seed_school_demo` fills a local database with fictional records. The Windows launcher runs it on each start. Each stage is remembered, so nothing is duplicated and rows you delete stay deleted. It refuses to run when `SCHOOL_PRODUCTION=1` and it never sends email.

Sign-in details are written to `data/demo-access.txt`. Keep that file private.

| Account | Shows |
|---|---|
| `sps.demo.admin` | Everything in `/office/` |
| `sps.demo.principal` | The Principal role: dashboard, reports and school records, without accounts and roles |
| `sps.demo.office` | An office account limited to admissions |
| `sps.demo.teacher` | Class teacher of Demo Class 8, also teaches mathematics in other sections |
| `sps.demo.teacher02` | Class teacher of Demo Class 6, also teaches English in other sections |
| `sps.demo.parent` | Parent with one linked child |
| `sps.demo.student01` | Student |

The set holds 26 students in 3 sections, 4 teachers, 3 other staff, timetables, 24 days of attendance, one published and one upcoming examination, homework, 6 months of fees, applications, enquiries and website content. Names contain "Demo", emails end in `example.test` (a reserved domain) and phone numbers are zeros. Every payment is marked `DEMO - no money received` and is counted separately from real collections.

Visitor and login statistics are not invented. They start at zero and count real use.

To remove the demo, see "Set up the real school" in `README.md`.

## Sources

The first ten "Demo assessment" mathematics scores come from the Kaggle Students Performance in Exams dataset (https://www.kaggle.com/datasets/spscientist/students-performance-in-exams) through a published preview (https://rstudio-pubs-static.s3.amazonaws.com/1256658_f83bee1d2ede4e9d9d637afc8406b548.html). No personal attributes were copied. Everything else was made up for this demo.

Photographs come from Wikimedia Commons. Authors and licences are listed at `/photo-credits/`. They are illustrative and do not show this school. The Figtree and Source Serif 4 fonts use the SIL Open Font License.
