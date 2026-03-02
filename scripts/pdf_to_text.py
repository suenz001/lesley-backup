import sys
import os

try:
    import PyPDF2
except ImportError:
    print("PyPDF2 not found. Attempting to install...")
    os.system("pip install PyPDF2")
    import PyPDF2

def convert_pdf_to_text(pdf_path):
    with open(pdf_path, 'rb') as f:
        reader = PyPDF2.PdfReader(f)
        text = ""
        for page_num in range(len(reader.pages)):
            text += reader.pages[page_num].extract_text()
    return text

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python pdf_to_text.py <pdf_path>")
        sys.exit(1)
    
    pdf_path = sys.argv[1]
    print(convert_pdf_to_text(pdf_path))
