# ADR-002: Async Processing with MongoDB-Based Job Queue

## Status

**Accepted** (simplified from previous pg-boss proposal)

## Context

File processing (text extraction, OCR, rule-based classification) takes 1-120+ seconds depending on document complexity. Upload performance target is 20 seconds. Processing must be asynchronous.

**Previous proposal used pg-boss** (PostgreSQL-backed queue). Rejected because:
- Would require PostgreSQL as additional infrastructure alongside MongoDB
- eagle-api is MongoDB-only — adding PostgreSQL for one feature is expensive overhead
- Node.js ecosystem has simpler alternatives

**Simplified approach**: Since eagle-api already uses MongoDB and Change Streams, use MongoDB as the job queue via a simple status field pattern.

## Decision

**Processing uses MongoDB document state + Change Stream worker pattern (no additional queue infrastructure).**

### Flow

```mermaid
flowchart TD
    UPLOAD[Upload] --> CLAM[ClamAV scan]
    CLAM --> STORE[Store to S3 Object Storage]
    STORE --> INSERT["MongoDB insert<br/>(status: 'pending')"]
    INSERT --> |Change Stream| WORKER[Async Worker]
    WORKER --> EXTRACT[Text extract]
    EXTRACT --> CLASSIFY[Classify]
    CLASSIFY --> UPDATE["Update doc<br/>status: 'processed'"]
    UPDATE --> |triggers| SYNC[Typesense sync]
```

### Job State Machine

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> processing
    processing --> processed
    processing --> failed: retryCount < 3
    failed --> pending: retry
    failed --> dead_letter: retryCount >= 3
```

### MongoDB Document Fields (Job Tracking)

```javascript
{
  processingStatus: { type: String, enum: ['pending', 'processing', 'processed', 'failed', 'dead_letter'] },
  processingStarted: Date,
  processingCompleted: Date,
  processingError: String,
  retryCount: { type: Number, default: 0 },
  workerId: String,  // which worker instance claimed it
}
```

### Worker Pattern

```javascript
// Worker uses Change Stream or periodic polling
const cursor = collection.watch([
  { $match: { 'fullDocument.processingStatus': 'pending' } }
]);

// Claim job atomically (prevents double-processing)
const job = await collection.findOneAndUpdate(
  { processingStatus: 'pending', _id: targetId },
  { $set: { processingStatus: 'processing', workerId, processingStarted: new Date() } },
  { returnDocument: 'after' }
);
```

### Why This Works for EAO Scale

- Upload volume: ~50-200 documents/day at peak
- No need for distributed queue at this scale
- MongoDB atomic `findOneAndUpdate` prevents double-processing
- Change Stream already wired up for Typesense sync — add another listener
- Failed jobs visible via simple MongoDB query
- Monitoring: `db.documents.countDocuments({ processingStatus: 'failed' })`

## Consequences

### Positive

- Zero new infrastructure (MongoDB already there)
- Change Stream pattern already proven in codebase (typesense-sync)
- Atomic job claiming prevents race conditions
- Simple monitoring (just query MongoDB)
- Dead letter collection for manual review
- Works with existing Helm deployment — no new pods needed

### Negative

- No built-in retry backoff (must implement in worker logic)
- No job priority/scheduling (FIFO only based on insertion order)
- Single MongoDB collection for both data and job state (could separate if needed)
- At very high scale (>10K docs/hour), dedicated queue would be better

### Neutral

- Worker runs in same eagle-api process or as separate process (configurable)
- If scale exceeds MongoDB queue capability, migrate to BullMQ (Redis-backed) without changing the API contract
