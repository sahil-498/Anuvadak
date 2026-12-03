import json
import pathlib
import os

def fix_blueprints():
    blueprints_dir = pathlib.Path("blueprints")
    if not blueprints_dir.exists():
        return
        
    for filepath in blueprints_dir.glob("*.json"):
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
            
        spec = data["spec"]
        roles = spec.get("roles", [])
        
        # Build entity names for FK fix
        entity_names = [e["name"] for e in spec.get("entities", [])]
        
        for entity in spec.get("entities", []):
            perms = entity.get("permissions", {})
            
            # Fix missing permissions
            for role in roles:
                if role not in perms:
                    perms[role] = "r"
                    
            # Ensure at least one 'crud'
            has_crud = False
            for r, p in perms.items():
                if set(p) == set("crud"):
                    has_crud = True
            
            if not has_crud and roles:
                perms[roles[0]] = "crud"
                
            entity["permissions"] = perms
            
            # Fix required fields
            fields = entity.get("fields", [])
            has_req = any(f.get("required") for f in fields)
            if not has_req and fields:
                fields[0]["required"] = True
                
            # Fix options count
            for f in fields:
                if f.get("type") == "choice" and "options" in f:
                    opts = f["options"]
                    if len(opts) > 8:
                        f["options"] = opts[:8]
                        
        # Fix orphan entities (e.g. event_planning)
        if filepath.stem == "event_planning":
            # Just add an FK from Attendee to Vendor, or Attendee to Event
            # wait, they are orphans. Let's just add an FK to Event.
            for e in spec["entities"]:
                if e["name"] in ("Vendor", "Attendee"):
                    # Add FK to first entity (usually Event)
                    if entity_names[0] != e["name"]:
                        e["fields"].append({
                            "name": entity_names[0].lower() + "_ref",
                            "type": "foreignkey",
                            "to": entity_names[0],
                            "required": False,
                            "unique": False
                        })

        # Save back
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            
if __name__ == "__main__":
    fix_blueprints()
