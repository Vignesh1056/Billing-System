import re
import os
from collections import defaultdict
from app import create_app

app = create_app()
# 1. Gather all registered endpoints
valid_endpoints = set()
for rule in app.url_map.iter_rules():
    valid_endpoints.add(rule.endpoint)

print("Valid Endpoints:")
for ep in sorted(valid_endpoints):
    print(f" - {ep}")

# 2. Search all files for url_for usages
url_for_pattern = re.compile(r"url_for\(['\"]([^'\"]+)['\"]")

def scan_directory(directory):
    mismatches = []
    for root, _, files in os.walk(directory):
        for file in files:
            if file.endswith(('.py', '.html', '.js')):
                filepath = os.path.join(root, file)
                with open(filepath, 'r', encoding='utf-8') as f:
                    content = f.read()
                    matches = url_for_pattern.findall(content)
                    for match in matches:
                        if match not in valid_endpoints and match != 'static':
                            mismatches.append((filepath, match))
    return mismatches

print("\nScanning 'routes'...")
route_mismatches = scan_directory('routes')
print("Scanning 'templates'...")
template_mismatches = scan_directory('templates')
print("Scanning 'static/js'...")
js_mismatches = scan_directory('static/js')

all_mismatches = route_mismatches + template_mismatches + js_mismatches

if all_mismatches:
    print("\nFound the following broken url_for calls:")
    for filepath, endpoint in all_mismatches:
        print(f" - File: {filepath} -> Endpoint: {endpoint}")
else:
    print("\nNo broken url_for calls found!")
