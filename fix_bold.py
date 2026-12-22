import glob

for file in glob.glob('d:/Project/Billing_webapp/billing_system/views/*.py'):
    with open(file, 'r', encoding='utf-8') as f:
        content = f.read()
    if 'bold=True' in content:
        content = content.replace('bold=True', 'weight="bold"')
        with open(file, 'w', encoding='utf-8') as f:
            f.write(content)
        print(f"Fixed {file}")
