# OCR Pipeline — Detailed Design

> **Note**: This document was written for the original Node.js multi-library approach. The production implementation uses **Docling microservice** (see [[Architecture Overview|Architecture-Overview#document-ingestion-pipeline-docling-microservice]]) which handles OCR via Tesseract CLI internally. The concepts here (confidence routing, page-level OCR, hybrid extraction) still apply — they're now encapsulated within Docling's pipeline rather than custom code. The Azure DI fallback section is superseded by Docling's VLM fallback (Granite-Docling-258M → GPT-4.1-mini).

## Overview

OCR is text extraction from images. Not AI inference. Not classification. Just: image → characters.

Two scenarios in DFL:
1. **Native PDFs** — already have text layer. Docling's standard pipeline extracts directly. No OCR needed.
2. **Scanned PDFs** — images of paper. Need OCR (Tesseract CLI within Docling) to get text.

Current `content-extract.js` handles scenario 1. This document covers extending it for scenario 2 + Office formats.

---

## Architecture

```mermaid
flowchart LR
    subgraph "content-extract.js (extended)"
        INPUT[File binary from<br/>S3 Object Storage] --> DETECT[Detector]
        DETECT --> ROUTER[Router]
        ROUTER --> EXT[Extractor]
    end

    DETECT -.- D_NOTES["Identifies:<br/>• MIME type<br/>• Has text layer?<br/>• Office format?<br/>• Email?"]

    EXT --> |pdf-parse| OUT
    EXT --> |Tesseract| OUT
    EXT --> |mammoth| OUT
    EXT --> |xlsx| OUT
    EXT --> |mailparser| OUT

    OUT["pages: string[]"] --> CHUNK[chunker.js]
    CHUNK --> MONGO[(MongoDB<br/>DocumentChunk)]
    MONGO --> |Change Stream| TS[(Typesense<br/>document_chunks)]
```

---

## Detection Logic

```javascript
const mime = require('mime-types');

function detectExtractionMethod(filePath, buffer) {
  const ext = path.extname(filePath).toLowerCase();
  const mimeType = mime.lookup(ext) || 'application/octet-stream';

  switch (true) {
    case mimeType === 'application/pdf':
      return hasPdfTextLayer(buffer) ? 'pdf-native' : 'pdf-ocr';
    case mimeType === 'application/vnd.openxmlformats-officedocument.wordprocessingml.document':
      return 'docx';
    case mimeType === 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet':
      return 'xlsx';
    case mimeType === 'application/vnd.openxmlformats-officedocument.presentationml.presentation':
      return 'pptx';
    case mimeType === 'message/rfc822' || ext === '.msg':
      return 'email';
    case mimeType.startsWith('image/'):
      return 'image-ocr';
    default:
      return 'unsupported';
  }
}

function hasPdfTextLayer(buffer) {
  // Quick heuristic: try pdf-parse, check if text content > threshold
  // If < 50 chars per page on average, likely scanned
  const data = await pdfParse(buffer, { max: 3 }); // only first 3 pages
  const avgCharsPerPage = data.text.length / Math.max(data.numpages, 1);
  return avgCharsPerPage > 50;
}
```

---

## Extractors

### 1. pdf-parse (Already Implemented)

Existing in `content-extract.js`. Extracts text from native PDFs.

```javascript
const pdfParse = require('pdf-parse');
// Already working — no changes needed
```

### 2. Tesseract (New — Scanned PDFs + Images)

**Package**: `tesseract.js` (pure JS, runs in Node.js, no system dependency)

Or: spawn `tesseract` CLI (higher quality, requires system install but easy in Docker).

```javascript
const Tesseract = require('tesseract.js');

async function ocrPages(pdfBuffer) {
  // Convert PDF pages to images using pdf-poppler or sharp
  const images = await pdfToImages(pdfBuffer); // renders each page as PNG

  const pages = [];
  for (const image of images) {
    const { data: { text } } = await Tesseract.recognize(image, 'eng', {
      logger: () => {} // suppress progress logs
    });
    pages.push(text);
  }
  return pages;
}
```

**Docker integration** (preferred for production — faster, better quality):

```dockerfile
# Add to eagle-api Dockerfile
RUN apk add --no-cache tesseract-ocr tesseract-ocr-data-eng poppler-utils

# poppler-utils provides pdftoppm for PDF → image conversion
```

```javascript
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');
const pExecFile = promisify(execFile);

async function ocrPdfCli(pdfPath, outputDir) {
  // Convert PDF pages to PNG
  await pExecFile('pdftoppm', ['-png', '-r', '300', pdfPath, `${outputDir}/page`], {
    timeout: 120_000, maxBuffer: 50 * 1024 * 1024
  });

  // OCR each page image
  const pageImages = fs.readdirSync(outputDir).filter(f => f.endsWith('.png')).sort();
  const pages = [];
  for (const img of pageImages) {
    const { stdout } = await pExecFile('tesseract', [`${outputDir}/${img}`, 'stdout'], {
      timeout: 30_000, maxBuffer: 10 * 1024 * 1024
    });
    pages.push(stdout);
  }
  return pages;
}
```

### 3. mammoth (New — DOCX)

```javascript
const mammoth = require('mammoth');

async function extractDocx(buffer) {
  const result = await mammoth.extractRawText({ buffer });
  // mammoth returns all text as one string — split on double newlines as "pages"
  const paragraphs = result.value.split(/\n\n+/);
  // Group paragraphs into ~4000 char pseudo-pages
  return groupIntoPseudoPages(paragraphs, 4000);
}
```

### 4. xlsx (New — Spreadsheets)

```javascript
const XLSX = require('xlsx');

async function extractXlsx(buffer) {
  const workbook = XLSX.read(buffer);
  const pages = [];
  for (const sheetName of workbook.SheetNames) {
    const sheet = workbook.Sheets[sheetName];
    const text = XLSX.utils.sheet_to_csv(sheet);
    pages.push(`[Sheet: ${sheetName}]\n${text}`);
  }
  return pages;
}
```

### 5. Email (New — .msg/.eml)

```javascript
const { simpleParser } = require('mailparser');

async function extractEmail(buffer) {
  const parsed = await simpleParser(buffer);
  const header = [
    `From: ${parsed.from?.text || 'Unknown'}`,
    `To: ${parsed.to?.text || 'Unknown'}`,
    `Date: ${parsed.date?.toISOString() || 'Unknown'}`,
    `Subject: ${parsed.subject || 'No subject'}`,
  ].join('\n');

  const body = parsed.text || parsed.html?.replace(/<[^>]+>/g, ' ') || '';
  return [`${header}\n\n${body}`];
}
```

---

## Processing Pipeline (Extended content-extract.js)

```javascript
async function extractContent(documentId) {
  const doc = await Document.findById(documentId);
  const buffer = await downloadFromStorage(doc.storageKey);

  const method = detectExtractionMethod(doc.originalName, buffer);

  let pages, metadata;
  switch (method) {
    case 'pdf-native':
      ({ pages, metadata } = await extractPdfNative(buffer));
      break;
    case 'pdf-ocr':
      pages = await ocrPdfCli(tempPath, tempDir);
      metadata = { ocrEngine: 'tesseract', quality: 'standard' };
      break;
    case 'docx':
      pages = await extractDocx(buffer);
      metadata = { extractor: 'mammoth' };
      break;
    case 'xlsx':
      pages = await extractXlsx(buffer);
      metadata = { extractor: 'xlsx' };
      break;
    case 'email':
      pages = await extractEmail(buffer);
      metadata = { extractor: 'mailparser' };
      break;
    case 'image-ocr':
      pages = [await ocrSingleImage(buffer)];
      metadata = { ocrEngine: 'tesseract' };
      break;
    default:
      throw new Error(`Unsupported format: ${method}`);
  }

  // Existing chunking pipeline (unchanged)
  const chunks = chunkPages(pages);

  // Store chunks in MongoDB (existing pattern)
  await DocumentChunk.deleteMany({ documentId });
  await DocumentChunk.insertMany(chunks.map(chunk => ({
    documentId,
    projectId: doc.project,
    documentName: doc.displayName,
    projectName: doc.projectName,
    allowed_roles: doc.allowed_roles,
    ...chunk,
    extractionMethod: method,
  })));

  // Update document processing status
  await Document.findByIdAndUpdate(documentId, {
    processingStatus: 'processed',
    processingCompleted: new Date(),
    extractionMethod: method,
    pageCount: pages.length,
    chunkCount: chunks.length,
  });

  // Change Stream auto-syncs chunks to Typesense — no manual sync needed
}
```

---

## Scanned PDF Detection Heuristic

Not all PDFs are either "all native text" or "all scanned". Some are mixed (e.g., cover page is native, appendix is scanned). Strategy:

```javascript
async function extractPdfSmart(buffer) {
  const data = await pdfParse(buffer);
  const pageTexts = splitByPages(data); // existing pdf-parse page splitting

  const results = [];
  for (let i = 0; i < pageTexts.length; i++) {
    if (pageTexts[i].trim().length > 50) {
      // Page has text — use it directly
      results.push(pageTexts[i]);
    } else {
      // Page has no/minimal text — OCR this page only
      const pageImage = await renderPdfPage(buffer, i + 1);
      const ocrText = await ocrSingleImage(pageImage);
      results.push(ocrText);
    }
  }
  return results;
}
```

This hybrid approach: native text where available, OCR only where needed. Faster + cheaper than blanket OCR.

---

## Azure Document Intelligence (Fallback)

For documents where Tesseract quality is insufficient (complex layouts, tables, handwriting):

```javascript
const { DocumentAnalysisClient, AzureKeyCredential } = require('@azure/ai-form-recognizer');

async function ocrAzureDI(buffer) {
  const client = new DocumentAnalysisClient(
    process.env.AZURE_DI_ENDPOINT,
    new AzureKeyCredential(process.env.AZURE_DI_KEY)
  );

  const poller = await client.beginAnalyzeDocument('prebuilt-read', buffer);
  const result = await poller.pollUntilDone();

  const pages = result.pages.map(page =>
    page.lines.map(line => line.content).join('\n')
  );
  return pages;
}
```

**When to use Azure DI over Tesseract:**
- Tesseract OCR confidence below 70% (reported by tesseract)
- Document flagged as "complex layout" (tables, multi-column)
- Manual retry triggered by human reviewer

**Cost**: ~$1.50 per 1000 pages. Only used for failed/low-quality Tesseract results.

---

## Performance Estimates

| Format | Method | Time Per Page | Time Per Document (10 pages) |
|--------|--------|---------------|------------------------------|
| PDF (native) | pdf-parse | <50ms | <500ms |
| PDF (scanned) | Tesseract CLI | 1-3s | 10-30s |
| PDF (scanned) | Azure DI | 2-5s | 20-50s |
| DOCX | mammoth | <100ms | <200ms |
| XLSX | xlsx | <200ms | <200ms |
| Email | mailparser | <50ms | <50ms |

At EAO volume (50-200 uploads/day), even with OCR, a single worker handles the load comfortably.

---

## Docker Requirements

```dockerfile
# Additional packages for eagle-api container
RUN apk add --no-cache \
  tesseract-ocr \
  tesseract-ocr-data-eng \
  tesseract-ocr-data-fra \
  poppler-utils
```

Total image size increase: ~50MB (Tesseract + language data + poppler).

---

## Existing Integration Points

| Existing Code | How OCR Connects |
|---------------|-----------------|
| `content-extract.js` | Extended with new extractors (same entry point) |
| `chunker.js` | Unchanged — receives pages[] regardless of extraction method |
| `collections.js` | Add `extractionMethod` field to document_chunks schema |
| `index.js` (change stream) | Unchanged — auto-syncs new chunks to Typesense |
| `typesenseProxy.js` | Unchanged — searches chunks same as before |
| `full-sync.js` | Unchanged — re-indexes all chunks including OCR'd |

**Key architectural win**: OCR output feeds into the SAME pipeline as native PDF text. No new indexes, no new search paths, no new security model.
