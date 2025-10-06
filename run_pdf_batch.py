from pdfedit import extract_all_data
import os

files = [
    'ISO_32000-2-2020_sponsored.pdf',
    'WAS_Certification_FInal_2020_FINAL.pdf',
    'Accessible-Games-Initiative-Tags-and-Criteria-March-2025.pdf',
    'mercedes-gla-suv-2013-x156-operators-manual-1.pdf',
    "St._Patrick's_Day_Parade (Orff Score).pdf",
    'DanielWestfall_Resume.pdf',
    'edited_document.pdf',
    'Mount Adapter for Praktica manual.pdf',
    'CPACCBoK.pdf',
    'IW Resume 030625.pdf'
]

cwd = os.getcwd()
for fn in files:
    path = os.path.join(cwd, fn)
    print('\n=== Processing:', fn)
    if not os.path.exists(path):
        print('  MISSING:', path)
        continue
    try:
        elements, doc, metadata = extract_all_data(path)
        types = {}
        for e in elements:
            t = e.get('type')
            types[t] = types.get(t, 0) + 1
        print('  Metadata:', {k:v for k,v in metadata.items() if v})
        print('  Elements total:', len(elements), ' types:', types)
    except Exception as e:
        print('  ERROR while processing:', e)
