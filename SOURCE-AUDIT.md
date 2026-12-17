# Spantanz Public School, Orai — source audit

## Identity and evidence

The project owner supplied **Spantanz Public School** and **Orai**. The archive describes a different institution, Modern English School in Chochinde, Mahad, Raigad. Renaming that school record would carry its contact details, staff and claims into a new institution's public pages. The implementation should initialize the school name and city from the owner's instructions and leave other institutional content pending publication.

| Requested information | What the archive contains | Publication decision |
| --- | --- | --- |
| Name, branding and address | Modern English School name, template icon, colour tokens, a Maharashtra address and unrelated fallback map pointing to Bengaluru | Use the owner's name and city. Await an approved logo, full address and map pin. |
| Phone, official email, office hours and social profiles | Values for Modern English School appear in the seed, footer, contact page and environment example | Omit those values. Enable contact links when the Orai office supplies them. |
| History, vision, mission and management | Sample founding story, motto, principal's name/message and example strategic statements | Await school-approved text and manager identification. The sample claims establishment in 2026 while also giving 30 years of service and a testimonial from a 2018 alumnus. |
| Curriculum, classes and calendar | Template describes Pre-K to Grade 12, CBSE, IBDP, departments, holiday dates and assessment practices | Await actual class offerings, affiliations, calendar and subjects. |
| Faculty, facilities and achievements | Six seeded staff records with stock portraits, example facilities, rankings, awards and illustrative numbers | Require faculty-approved details, real facilities, evidence and permission for portraits before publishing. |
| Admissions and fees | Sample age cutoff, assessment, scholarships and dates in frontend copy | Use editable guidance and functional forms. Await actual intake dates, eligibility, fee/refund schedule and required documents. |
| Student life, announcements and testimonials | Four seed events dated relative to database setup, three announcements, eight gallery items and four attributed quotes | Start with no published records from the seed. Obtain approved entries with actual dates and consent. |
| Media, downloads, policies and disclosures | External stock-image URLs and code fields for media. The sole file in public/ is robots.txt | Obtain school photography, logo, permissions, syllabus files, policy texts, disclosures and any school videos. |

## Inventory and integrity

The supplied MES-main(1).zip has 85 file entries, 39 directory entries and 445,138 uncompressed file bytes. All 85 extracted files matched their archive contents. SHA-256 of the original archive is `c1a85ccf9ea61087480523f9f7d902a197405e75364d447c923e49a3ad2c1b5f`. No PDF, Office file, photograph, video, font or image file was included. The accompanying Pasted text(2).txt is the implementation brief.

| Area | Contents and reuse value |
| --- | --- |
| Root configuration and tooling | README, dependency manifest and lock, Next/Tailwind/PostCSS/TypeScript config, middleware, ignore rules, environment example and local authoring preferences. Lockfile records Next 15.5.18, React 19.2.6, TypeScript 5.9.3, Tailwind 3.4.19 and Supabase JS 2.105.4. Local authoring preferences carry no school content. |
| src/app · 35 files | Eight public pages, global styles, layout, loading/error states, sitemap/robots handling, admin login/logout, seven admin management areas, dashboard overview and three submission routes. The public information architecture and admin workflows are useful design references. |
| src/components · 29 files | Eleven home sections, event card, two staff components, gallery/lightbox, three validated forms, four navigation/theme components, a theme provider and six UI components. Responsive navigation, gallery filters, directory search and form feedback are reusable interaction patterns. |
| src/lib and src/types · 7 files | Site, grade and department constants, query functions, formatting helpers, three Supabase clients/session helpers and record types. Field definitions are useful when mapping enquiries, staff and published content. |
| supabase · 2 files | PostgreSQL schema and explicitly labeled sample seed. Ten tables cover school information, faculty, events, announcements, gallery, admissions enquiries, testimonials, subscribers, contact messages and admins. Schema includes update triggers, RLS and four public media buckets. |
| public · 1 file | Search-crawler instructions. Social metadata refers to og-default.jpg, which is missing. No genuine logo, stationery, campus or portrait asset could be recovered. |

## Existing workflows and gaps

| Workflow in the brief | Baseline implementation | Engineering implication |
| --- | --- | --- |
| Public website | Marketing pages, announcement ticker, testimonials, faculty directory and filtered image gallery | Add editable facilities, student life, policies/disclosures, news/event detail and downloads. Existing syllabus links lead to a hash. Event cards lead to anchors on a listing. |
| Content management | Editors for events, faculty, announcements, testimonials, settings, admissions enquiries and gallery. Four dashboard counters query the database. | Provide searchable, paginated administration for additional records, including contact tickets, classes, subjects, content and files. |
| Admission applications | Public enquiry form accepts contact and proposed grade and saves a row with status. Admin can change enquiry status. | Separate enquiries from full applications. Collect required applicant details, validate dates, guard document access, return a private tracking reference and expose applicant-safe status. |
| Contact and outreach | Contact and newsletter endpoints store records through a server-side Supabase service role | Implement staff handling and authorized email delivery. Require verified sender/recipient configuration before sending mail externally. |
| School portals | Supabase authentication and admins table only. Admin layout renders a warning for signed-in non-admins. Database policies restrict access to protected rows. | Model teacher/class assignments, student accounts and parent/child links. Enforce role and record scope on every list, mutation and download. |
| Academic and finance records | No students, parents, attendance, subject enrolment, timetable, assignments, results, fees or payment history tables | Add a relational academic model with staff workflows and scoped family views. Recorded payments require a real receipt or authorized source. |
| Private uploads | Four public buckets for faculty, gallery, events and school media. Gallery upload uses a filename-derived key. | Separate approved public media from private admissions and learner files. Limit accepted files, verify actual contents and enforce staff/record checks on private downloads. |
| Verification and operation | README describes Vercel/Supabase setup. The archive contains example settings and no automated test suite or deployment receipt. | Exercise migrations, validation, storage, role isolation and content publication against a clean database. Record observed results and distinguish local execution from verified hosting. |

## Implementation sequence

1. Establish the owner-specified name and city, common navigation and a publication workflow. Retain public-site concepts from the uploaded template. Display clear empty states for information that requires school approval.
2. Build a Django application with local SQLite persistence and Django authentication, ORM migrations and staff administration. This changes the runtime from the Next.js/Supabase template so local workflows can be exercised without a Supabase project. Preserve the uploaded archive as the original reference.
3. Implement admissions, contact and applicant tracking separately from public content. Keep personal documents out of public media and give staff a way to process submissions.
4. Model students, guardians, teachers and class relationships before exposing timetable, attendance, assignments, results or fee records. Validate access across two unrelated classes or families.
5. Test the actual build, describe installation, and record which workflows have been exercised. Configure and verify hosting, mail and approved institutional content separately. This source audit records initial conditions; the release's testing report records verified delivery.


## Update, 17 December 2026

The audit above describes the first delivery. The Django project was then extended into the full school system. Existing tables were migrated in place and no record was deleted. Current features are in `PROGRESS.md`.
