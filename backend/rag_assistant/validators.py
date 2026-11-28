import os
import re
import hashlib
import zipfile
import io
from django.core.exceptions import ValidationError

MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024  # 15 MB
ALLOWED_EXTENSIONS = {'.pdf', '.docx', '.txt'}

ALLOWED_MIME_TYPES = {
    'pdf': {'application/pdf', 'application/x-pdf', 'application/acrobat'},
    'docx': {
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'application/zip',
        'application/x-zip-compressed',
        'application/octet-stream',
    },
    'txt': {'text/plain', 'text/x-plain', 'text/csv', 'application/octet-stream'}
}


def sanitize_filename(filename: str) -> str:
    """
    Strips directory traversal, illegal path characters, and normalizes extensions.
    """
    base_name = os.path.basename(filename)
    # Remove any dangerous characters except alphanumeric, underscore, dash, and dot
    clean_name = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', base_name)
    # Prevent hidden files or multiple consecutive dots
    clean_name = re.sub(r'\.{2,}', '.', clean_name).lstrip('.')
    return clean_name or "knowledge_document"


def validate_knowledge_document_file(uploaded_file):
    """
    Comprehensive document file validation:
    1. Rejects missing, unreadable, or empty files.
    2. Enforces maximum size limit (15MB).
    3. Validates file extension (.pdf, .docx, .txt).
    4. Validates MIME type.
    5. Validates header magic bytes & internal document structure.
    6. Ensures file is not binary executable or corrupted.
    """
    if not uploaded_file:
        raise ValidationError("No document file was provided.")

    # 1. File size checks
    file_size = getattr(uploaded_file, 'size', 0)
    if file_size <= 0:
        raise ValidationError("Uploaded file is empty (0 bytes). Please upload a valid document.")
    if file_size > MAX_FILE_SIZE_BYTES:
        max_mb = MAX_FILE_SIZE_BYTES // (1024 * 1024)
        raise ValidationError(f"File size exceeds maximum allowed limit of {max_mb} MB.")

    # 2. File extension check
    orig_name = uploaded_file.name or ""
    _, ext = os.path.splitext(orig_name.lower())
    if ext not in ALLOWED_EXTENSIONS:
        allowed_list = ", ".join(ALLOWED_EXTENSIONS)
        raise ValidationError(
            f"Unsupported file format '{ext}'. Supported formats are: {allowed_list}"
        )

    file_format = ext.lstrip('.').upper()  # 'PDF', 'DOCX', 'TXT'

    # 3. MIME type check
    content_type = (getattr(uploaded_file, 'content_type', '') or '').lower()
    allowed_mimes = ALLOWED_MIME_TYPES.get(ext.lstrip('.'), set())
    if content_type and allowed_mimes and content_type not in allowed_mimes:
        # Some browsers might send application/octet-stream; if so, we defer to deep inspection below
        if content_type != 'application/octet-stream':
            raise ValidationError(
                f"MIME type '{content_type}' does not match expected format for {file_format}."
            )

    # 4. Deep Inspection & Magic Bytes Verification
    uploaded_file.seek(0)
    header_bytes = uploaded_file.read(4096)
    uploaded_file.seek(0)

    if not header_bytes:
        raise ValidationError("Unable to read content from the uploaded file.")

    # Check for executable / script magic headers (ELF, Windows PE MZ, shell script)
    if header_bytes.startswith(b'MZ') or header_bytes.startswith(b'\x7fELF') or header_bytes.startswith(b'#!'):
        raise ValidationError("Executable binaries and shell scripts are strictly prohibited.")

    hasher = hashlib.sha256()

    if file_format == 'PDF':
        # PDF files must start with %PDF- (or contain it in the first 1024 bytes)
        if b'%PDF-' not in header_bytes[:1024]:
            raise ValidationError("Invalid or corrupted PDF file. Missing valid PDF header signature.")

    elif file_format == 'DOCX':
        # DOCX is an OpenXML ZIP archive starting with PK\x03\x04
        if not header_bytes.startswith(b'PK\x03\x04'):
            raise ValidationError("Invalid or corrupted DOCX file. Missing valid OpenXML archive header.")
        
        # Verify ZIP structure and mandatory document.xml part
        try:
            uploaded_file.seek(0)
            file_bytes = io.BytesIO(uploaded_file.read())
            uploaded_file.seek(0)
            
            if not zipfile.is_zipfile(file_bytes):
                raise ValidationError("Invalid DOCX file: Archive is corrupted or unreadable.")
            
            with zipfile.ZipFile(file_bytes, 'r') as zf:
                # Must contain word/document.xml or [Content_Types].xml
                namelist = zf.namelist()
                if not any('word/document.xml' in name or '[Content_Types].xml' in name for name in namelist):
                    raise ValidationError("Invalid DOCX format: Document structure missing internal OpenXML payload.")
        except zipfile.BadZipFile:
            raise ValidationError("Corrupted DOCX document: archive cannot be extracted.")
        except Exception as e:
            if isinstance(e, ValidationError):
                raise
            raise ValidationError(f"Failed to validate DOCX document integrity: {str(e)}")

    elif file_format == 'TXT':
        # Plain text must not contain binary null characters and must be valid UTF-8/ASCII
        if b'\x00' in header_bytes:
            raise ValidationError("Plain text document contains binary or null characters.")
        try:
            header_bytes.decode('utf-8', errors='strict')
        except UnicodeDecodeError:
            try:
                header_bytes.decode('latin-1', errors='strict')
            except Exception:
                raise ValidationError("Plain text document is not encoded in valid UTF-8 or ASCII format.")

    # Calculate full SHA-256 hash for document integrity and deduplication check
    uploaded_file.seek(0)
    for chunk in iter(lambda: uploaded_file.read(65536), b''):
        hasher.update(chunk)
    file_hash = hasher.hexdigest()

    # Reset file pointer for subsequent storage operations
    uploaded_file.seek(0)

    clean_name = sanitize_filename(orig_name)

    return {
        'format': file_format,
        'size': file_size,
        'hash': file_hash,
        'sanitized_name': clean_name
    }
