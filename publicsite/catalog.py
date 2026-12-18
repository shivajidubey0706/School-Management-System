# Editorial sections can be published independently as school information is verified.
PAGES = {
    "about": ("About us", "Who we are, what we believe and how we work with families."),
    "principal": ("Principal's message", "A welcome from the head of our school."),
    "vision": ("Vision & mission", "The purpose and values that guide everyday school life."),
    "academics": ("Academics", "How we teach, assess and support every learner."),
    "classes": ("Classes & curriculum", "What students learn at each stage of school."),
    "faculty": ("Faculty & staff", "Meet the people behind our classrooms and school office."),
    "facilities": ("Facilities", "Campus infrastructure, classrooms and student services."),
    "admissions": ("Admissions", "Apply online, ask about eligibility or track a submitted application."),
    "fees": ("Fees & refunds", "Fee schedules, payment guidance and refund policies."),
    "student-life": ("Student life", "Clubs, cultural activities, sports and student achievements."),
    "events": ("Events & activities", "What is coming up, and what we have done together."),
    "gallery": ("Gallery", "Explore photographs and videos published by the school."),
    "news": ("News & announcements", "News, events and announcements from the school office."),
    "careers": ("Careers", "Teach with us. Apply online and follow your application."),
    "contact": ("Contact us", "Visit, call or write to the school office."),
    "faq": ("Frequently asked questions", "Find help with online applications and school services."),
    "privacy": ("Privacy policy", "How this website and the school portal handle personal data."),
    "terms": ("Terms & conditions", "Terms for the school’s online services."),
    "disclosures": ("Public disclosures", "School-issued disclosures and downloadable documents."),
}
PAGE_CHOICES = [(k, v[0]) for k, v in PAGES.items()] + [("home", "Home")]

# Navigation shown in the header. Each group becomes a dropdown menu.
NAVIGATION = [
    ("About", ["about", "principal", "vision", "faculty", "facilities", "careers"], "campus"),
    ("Academics", ["academics", "classes", "admissions", "fees"], "library"),
    ("School life", ["student-life", "events", "gallery", "news"], "stage"),
]

# Bundled photographs illustrate each section until the school publishes its own.
PAGE_PHOTOS = {
    "about": "corridor", "principal": "library", "vision": "campus", "academics": "library", "classes": "pencils",
    "faculty": "classroom", "facilities": "lab", "student-life": "stage", "events": "stage", "gallery": "art",
    "news": "campus", "careers": "classroom", "admissions": "corridor", "fees": "books", "contact": "campus",
}
