import sys
import os
import re

def get_pdf_metadata(pdf_path):
    try:
        with open(pdf_path, 'rb') as f:
            content = f.read()
            
            # Pattern 1: /Title ( ... )
            match = re.search(rb'/Title\s*\((.*?)\)', content, re.DOTALL)
            if match:
                title_bytes = match.group(1)
                if title_bytes.startswith(b'\xfe\xff'):
                    return title_bytes[2:].decode('utf-16be', errors='ignore')
                try:
                    return title_bytes.decode('utf-8')
                except:
                    return title_bytes.decode('big5', errors='ignore')
            
            # Pattern 2: /Title < ... >
            match_hex = re.search(rb'/Title\s*<(.*?)>', content, re.DOTALL)
            if match_hex:
                hex_str = match_hex.group(1).replace(b' ', b'').replace(b'\n', b'').replace(b'\r', b'')
                try:
                    title_bytes = bytes.fromhex(hex_str.decode())
                    if title_bytes.startswith(b'\xfe\xff'):
                        return title_bytes[2:].decode('utf-16be', errors='ignore')
                    try:
                        return title_bytes.decode('utf-8')
                    except:
                        return title_bytes.decode('big5', errors='ignore')
                except:
                    pass
    except:
        pass
    return "Unknown"

if __name__ == "__main__":
    for f in sorted(os.listdir('/home/ubuntu/.openclaw/workspace/legal_audit/references')):
        if f.endswith('.pdf'):
            path = os.path.join('/home/ubuntu/.openclaw/workspace/legal_audit/references', f)
            print(f"{f} | {get_pdf_metadata(path)}")
