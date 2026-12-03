import argparse
import json
import random
from pathlib import Path

_ROOT = Path(__file__).parent.parent
_DATA = _ROOT / "data"
_DATASET_FILE = _DATA / "dataset.jsonl"
_TRAIN_FILE = _DATA / "train.jsonl"
_TEST_FILE = _DATA / "test.jsonl"

def main():
    if not _DATASET_FILE.exists():
        print("dataset.jsonl not found")
        return
        
    records = []
    with open(_DATASET_FILE, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                records.append(json.loads(line))
                
    # Group by domain
    by_domain = {}
    for r in records:
        d = r.get("domain", "unknown")
        if d not in by_domain:
            by_domain[d] = []
        by_domain[d].append(r)
        
    num_domains = len(by_domain)
    if num_domains == 0:
        return
        
    # We want ~100 test rows total, stratified by domain
    test_per_domain = max(1, 100 // num_domains)
    
    random.seed(1)
    
    train = []
    test = []
    
    for d, dom_records in by_domain.items():
        random.shuffle(dom_records)
        # Never put an entire domain in the test set: the classifier must see
        # every domain during training, even for small datasets.
        split_idx = min(test_per_domain, max(0, len(dom_records) - 1))
        test.extend(dom_records[:split_idx])
        train.extend(dom_records[split_idx:])
        
    with open(_TRAIN_FILE, "w", encoding="utf-8") as f:
        for r in train:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            
    with open(_TEST_FILE, "w", encoding="utf-8") as f:
        for r in test:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            
    print(f"Split {len(records)} records: {len(train)} train, {len(test)} test")

if __name__ == "__main__":
    main()
