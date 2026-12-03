"""Stable domain labels supported by the classifier contract."""

CLASSIFIER_DOMAINS: tuple[str, ...] = (
    "library",
    "inventory",
    "clinic",
    "school",
    "hr",
    "gym",
    "hotel",
    "restaurant",
    "pharmacy",
    "car_rental",
    "event_planning",
    "hostel",
    "salon",
    "warehouse",
    "ngo_donations",
    "college_admissions",
    "helpdesk_tickets",
    "real_estate",
    "vet_clinic",
    "tuition_center",
    "bookstore",
    "laundry",
    "parking",
    "coworking_space",
    "courier",
)

# Backwards-compatible classifier-label alias.
ALL_DOMAINS = CLASSIFIER_DOMAINS
