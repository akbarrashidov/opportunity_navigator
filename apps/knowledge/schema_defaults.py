"""Default AttributeSchema definitions. `bootstrap` loads them; if they change here,
bootstrap creates a new schema version and only new/changed keys are re-researched.

critical=True (money / visa / work rights) ⇒ min_sources ≥ 3 independent domains.
"""
from .models import FIELD_KEYS


def A(key, label_uz, description, value_type="text", ttl_days=180, critical=False, min_sources=None, options=None):
    return {
        "key": key,
        "label_uz": label_uz,
        "description": description,
        "value_type": value_type,
        "options": options or [],
        "ttl_days": ttl_days,
        "critical": critical,
        "min_sources": min_sources or (3 if critical else 1),
    }


COUNTRY = [
    A("safety", "Xavfsizlik", "Overall safety for international students: crime level, notable risks, official travel advisories.", ttl_days=180),
    A("student_work_hours", "Talabaning ishlash huquqi", "Legal part-time work limit for international students on a student visa (hours/week in term time and holidays) and any permit needed.", "number", 120, True),
    A("part_time_wage", "Yarim stavka ish haqi", "Typical/minimum hourly wage for student part-time jobs (local currency).", "money", 120, True),
    A("post_study_work_visa", "O'qishdan keyingi ish vizasi", "Post-study work visa: name, duration, eligibility.", ttl_days=120, critical=True),
    A("residence_path", "Doimiy yashash yo'li", "Path from student/graduate status to permanent residence: steps and years required.", ttl_days=180, critical=True),
    A("rent_monthly", "Ijara (oyiga)", "Typical monthly rent for a student (dorm and private room), in local currency.", "money", 120, True),
    A("food_monthly", "Oziq-ovqat (oyiga)", "Typical monthly food cost for a student, local currency.", "money", 120, True),
    A("transport_monthly", "Transport (oyiga)", "Monthly public transport pass price (student price if any).", "money", 120, True),
    A("monthly_cost_total", "Oylik umumiy xarajat", "Total monthly living cost for a student; prefer the amount the visa/immigration authority requires as proof of funds.", "money", 120, True),
    A("tuition_range", "O'qish narxi oralig'i", "Annual tuition range for international students at public and private universities (bachelor and master).", "money", 180, True),
    A("visa_requirements_uz", "O'zbekiston fuqarolari uchun viza talablari", "Student visa requirements for citizens of Uzbekistan: visa type, documents, proof of funds, where to apply, fees, processing time.", ttl_days=90, critical=True),
    A("visa_refusal_reasons", "Vizani rad etishning asosiy sabablari", "Common reasons student visas are refused (for Uzbek or Central Asian applicants if available).", "list", 180),
    A("language_requirements", "Til talablari", "Language test requirements for admission (IELTS/TOEFL/local language tests like TOPIK, TestDaF, YÖS etc.) and typical minimum scores.", ttl_days=180),
    A("hidden_costs", "Yashirin xarajatlar", "Mandatory extra costs: health insurance, deposits, blocked account, visa/residence permit fees, application fees, semester fees.", "list", 120, True),
    A("healthcare_students", "Talabalar uchun tibbiy xizmat", "How international students access healthcare: mandatory insurance scheme, cost, coverage.", ttl_days=180),
    A("graduate_job_market", "Bitiruvchilar uchun mehnat bozori", "Job market for international graduates by field: in-demand fields, language needs, typical starting salaries.", ttl_days=365),
    A("top_universities_by_field", "Yo'nalishlar bo'yicha yetakchi universitetlar", "Leading universities by field (based on research output / reputation from open sources; do NOT copy QS/THE tables).", "list", 365),
    A("country_scholarships", "Davlat stipendiyalari", "Government / national scholarship programmes for international (ideally Uzbek) students: name, coverage, official URL.", "list", 120),
    A("uzbek_community", "O'zbek diasporasi", "Presence of Uzbek students/community: numbers, associations, embassy/consulate.", ttl_days=365),
]

CITY = [
    A("rent_monthly", "Ijara (oyiga)", "Typical monthly rent for a student room in this city.", "money", 120, True),
    A("transport_monthly", "Transport (oyiga)", "Monthly public transport pass price in this city.", "money", 120),
    A("student_life", "Talabalik hayoti", "Student life: climate, size, international student population.", ttl_days=365),
]

UNIVERSITY = [
    A("official_website", "Rasmiy sayt", "Official website URL of the university's international admissions page.", ttl_days=365),
    A("world_ranking", "Dunyo reytingi", "Position in a global ranking (QS World University Rankings preferred, else THE or ARWU): number_min = rank (lower bound of a band like 501-510), value_text = ranking name + year.", "number", 365),
    A("fields_offered", "Yo'nalishlar", "Broad fields with degree programmes open to international students; items ⊆ the options.", "list", 365, options=FIELD_KEYS),
    A("programs", "Dasturlar", "Degree programmes offered to international students (especially English-taught), grouped by level.", "list", 180),
    A("tuition", "O'qish narxi", "Annual tuition for international students by level (bachelor/master/PhD).", "money", 120, True),
    A("dorm_cost", "Yotoqxona narxi", "University dormitory monthly cost and availability for international students.", "money", 120, True),
    A("research_strengths", "Ilmiy yo'nalishlari", "Research strengths (use OpenAlex, ROR, Wikidata, the university's own pages; never copy QS/THE ranking tables).", "list", 365),
    A("university_scholarships", "Universitet stipendiyalari", "Scholarships/tuition waivers offered by the university to international students.", "list", 120),
    A("admission_requirements", "Qabul talablari", "Admission requirements for international applicants: documents, GPA, language scores, entrance exams.", ttl_days=180),
    A("application_deadlines", "Ariza muddatlari", "Application deadlines for international students (per intake).", "date", 120, True),
]

PROGRAM = [
    A("tuition", "O'qish narxi", "Annual tuition for this programme for international students.", "money", 120, True),
    A("duration", "Davomiyligi", "Duration of the programme.", ttl_days=365),
    A("language_of_instruction", "O'qitish tili", "Language of instruction and required test scores.", ttl_days=365),
    A("admission_requirements", "Qabul talablari", "Programme-specific admission requirements.", ttl_days=180),
    A("application_deadline", "Ariza muddati", "Application deadline for international applicants.", "date", 120, True),
]

GRANT = [
    A("provider", "Grant beruvchi", "Organisation that funds the scholarship.", ttl_days=365),
    A("official_url", "Rasmiy sahifa", "Official page of the scholarship.", ttl_days=180),
    A("coverage", "Qoplash turi", "What it covers; options: full (tuition + living), partial, tuition (tuition only).", "enum", 120, True, options=["full", "partial", "tuition"]),
    A("amount", "Miqdori", "Monthly stipend / total amount.", "money", 120, True),
    A("eligible_levels", "Darajalar", "Study levels eligible.", "list", 180, options=["bachelor", "master", "phd", "short"]),
    A("eligible_fields", "Yo'nalishlar", "Fields of study eligible; empty list if all fields.", "list", 180, options=FIELD_KEYS),
    A("open_to_uzbek", "O'zbekiston fuqarolari uchun ochiqmi", "Whether citizens of Uzbekistan are eligible.", "bool", 120, True),
    A("min_gpa", "Minimal GPA", "Minimum GPA required; convert to a 5-point scale only if the source states the scale.", "number", 180),
    A("min_ielts", "Minimal IELTS", "Minimum IELTS score (or equivalent) required.", "number", 180),
    A("deadline", "Muddat", "Application deadline for the next intake (YYYY-MM-DD) and whether it recurs yearly.", "date", 60, True),
    A("required_documents", "Kerakli hujjatlar", "Documents required to apply.", "list", 180),
    A("selection_process", "Tanlov jarayoni", "Selection stages (documents, interview, exams) and timeline.", ttl_days=180),
]

COMPANY = [
    A("sponsorship_programs", "Homiylik dasturlari", "Scholarships, internships or sponsorships offered to students.", "list", 180),
    A("hiring_international", "Xorijiy bitiruvchilarni ishga olish", "Whether and how the company hires international graduates.", ttl_days=365),
]

DEFAULTS = {
    "country": COUNTRY,
    "city": CITY,
    "university": UNIVERSITY,
    "program": PROGRAM,
    "grant": GRANT,
    "company": COMPANY,
}
