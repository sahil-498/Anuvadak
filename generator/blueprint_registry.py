"""Blueprint IDs map to catalog domains, independently of model labels.

An unmapped classifier domain is represented by its own catalog domain, not
by assigning it an unrelated trained classifier label.
"""
from __future__ import annotations

import re
from collections.abc import Mapping

from generator.domains import CLASSIFIER_DOMAINS

# Domains not represented among the shipped classifier labels.
UNMODELED_BLUEPRINT_DOMAINS = frozenset({"equipment_maintenance"})
CATALOG_DOMAINS = frozenset(CLASSIFIER_DOMAINS) | UNMODELED_BLUEPRINT_DOMAINS

# Keys are unique blueprint IDs and must equal their existing file stems.
BLUEPRINT_REGISTRY: dict[str, str] = {
    "library": "library",
    "library_interlibrary_requests": "library",
    "library_catalog_corrections": "library",
    "library_hold_requests": "library",
    "library_circulation": "library",
    "library_donations": "library",
    "library_reading_programs": "library",
    "inventory": "inventory",
    "inventory_writeoffs": "inventory",
    "inventory_reorder_settings": "inventory",
    "purchase_requisitions": "inventory",
    "inventory_receipts": "inventory",
    "supplier_qualification": "inventory",
    "stocktake_review": "inventory",
    "clinic": "clinic",
    "school": "school",
    "school_transport_rosters": "school",
    "school_attendance": "school",
    "school_examinations": "school",
    "school_incidents": "school",
    "hr": "hr",
    "staff_certifications": "hr",
    "training_completion": "hr",
    "staff_onboarding": "hr",
    "leave_approvals": "hr",
    "expense_claims": "hr",
    "gym": "gym",
    "gym_equipment_orientations": "gym",
    "gym_progress": "gym",
    "hotel": "hotel",
    "hotel_rate_review": "hotel",
    "hotel_room_blocks": "hotel",
    "hotel_housekeeping": "hotel",
    "hotel_lost_and_found": "hotel",
    "restaurant": "restaurant",
    "restaurant_waste_records": "restaurant",
    "restaurant_menu_review": "restaurant",
    "restaurant_food_safety": "restaurant",
    "restaurant_recipes": "restaurant",
    "pharmacy": "pharmacy",
    "pharmacy_storage_readings": "pharmacy",
    "pharmacy_supplier_returns": "pharmacy",
    "car_rental": "car_rental",
    "rental_condition_reports": "car_rental",
    "fleet_mileage": "car_rental",
    "event_planning": "event_planning",
    "event_volunteer_shifts": "event_planning",
    "event_sponsor_deliverables": "event_planning",
    "event_speaker_review": "event_planning",
    "event_feedback": "event_planning",
    "hostel": "hostel",
    "hostel_bed_inventory": "hostel",
    "hostel_room_handovers": "hostel",
    "salon": "salon",
    "salon_staff_availability": "salon",
    "salon_supply_usage": "salon",
    "warehouse": "warehouse",
    "warehouse_loading_checks": "warehouse",
    "warehouse_putaway": "warehouse",
    "warehouse_damage_reports": "warehouse",
    "warehouse_picking": "warehouse",
    "ngo_donations": "ngo_donations",
    "ngo_volunteer_hours": "ngo_donations",
    "ngo_campaign_budget_reviews": "ngo_donations",
    "ngo_grant_applications": "ngo_donations",
    "ngo_pledges": "ngo_donations",
    "college_admissions": "college_admissions",
    "admissions_interviews": "college_admissions",
    "admissions_document_review": "college_admissions",
    "helpdesk_tickets": "helpdesk_tickets",
    "service_change_requests": "helpdesk_tickets",
    "it_asset_requests": "helpdesk_tickets",
    "support_article_review": "helpdesk_tickets",
    "real_estate": "real_estate",
    "property_listing_readiness": "real_estate",
    "property_offers": "real_estate",
    "vet_clinic": "vet_clinic",
    "veterinary_referrals": "vet_clinic",
    "veterinary_vaccinations": "vet_clinic",
    "tuition_center": "tuition_center",
    "tuition_fee_schedules": "tuition_center",
    "tuition_coursework": "tuition_center",
    "bookstore": "bookstore",
    "bookstore_customer_returns": "bookstore",
    "laundry": "laundry",
    "laundry_quality_checks": "laundry",
    "parking": "parking",
    "parking_lot_inspections": "parking",
    "parking_permits": "parking",
    "parking_appeals": "parking",
    "coworking_space": "coworking_space",
    "coworking_membership_pauses": "coworking_space",
    "coworking_visitors": "coworking_space",
    "courier": "courier",
    "courier_delivery_exceptions": "courier",
    "courier_route_manifests": "courier",
    "equipment_maintenance": "equipment_maintenance",
    "equipment_decommissioning": "equipment_maintenance",
    "equipment_inspections": "equipment_maintenance",
    "equipment_calibration": "equipment_maintenance",
}


def validate_blueprint_registry(registry: Mapping[str, str]) -> None:
    """Reject invalid IDs or unsupported domain mappings before catalog use."""
    for blueprint_id, domain in registry.items():
        if not isinstance(blueprint_id, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", blueprint_id):
            raise ValueError("Invalid blueprint registry ID")
        if not isinstance(domain, str) or domain not in CATALOG_DOMAINS:
            raise ValueError(f"Unsupported catalog domain for {blueprint_id!r}")


validate_blueprint_registry(BLUEPRINT_REGISTRY)
