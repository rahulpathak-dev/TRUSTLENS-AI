import argparse
from pathlib import Path
from .vector_search import INDEX_DIR, build_index

parser = argparse.ArgumentParser(description="Build the OpenCLIP/FAISS index from an authorized JSON image manifest")
parser.add_argument("manifest", type=Path)
parser.add_argument("--destination", type=Path, default=INDEX_DIR)
args = parser.parse_args()
print(f"Indexed {build_index(args.manifest, args.destination)} authorized images")
