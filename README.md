# MoveMail

A Python utility for migrating email messages between IMAP servers using MongoDB as an intermediate storage layer.

## Purpose

MoveMail facilitates email migration through a two-step process:

1. **Export**: Download messages from a source IMAP server and store them in a local MongoDB database
2. **Import**: Upload messages from the MongoDB database to a destination IMAP server

This approach provides local verification and backup during email migration, ensuring data integrity and allowing for recovery if issues occur during the transfer process.

## Requirements

- Python 3.x
- MongoDB instance (local or remote)
- Required Python packages:
  - `imap-tools`
  - `pymongo`
  - Standard library: `imaplib`, `email`, `hashlib`, `argparse`, `datetime`

## Command Line Usage

```bash
python3 movemail.py -u USERNAME [OPTIONS]
```

### Required Arguments

- `-u, --user USERNAME`: Username for the mailbox (required)

### Server Options (one required)

- `-e, --exportserver HOSTNAME`: Mail server to export from (stores mail in database)
- `-i, --importserver HOSTNAME`: Mail server to import to (retrieves mail from database)

### Filtering Options

- `-w, --week`: Process only messages from the past week
- `-m, --month`: Process only messages from the past 31 days

**Note**: `--week` and `--month` are mutually exclusive options.

## Features

### Export Mode (`--exportserver`)

- Downloads messages via IMAP from the specified server
- Stores messages in MongoDB with deduplication
- Handles large messages (>1MB) by saving to separate files
- Generates unique message IDs for messages missing proper headers
- Tracks last processed UID per folder for incremental updates
- Skips common system folders (Trash, Junk, Archive, etc.)
- Creates failure log for problematic messages

### Import Mode (`--importserver`)

- Reads messages from MongoDB database
- Creates missing folders on destination server
- Uploads messages while preserving original dates and flags
- Updates database records with destination UIDs
- Handles both file-stored and database-stored messages
- Provides progress tracking and error reporting

### Data Management

- **MongoDB Collections**:
  - `mail`: Stores email messages and metadata
  - `folder`: Tracks folder information and last processed UIDs
  
- **Message Storage**:
  - Small messages (<1MB): Stored directly in MongoDB
  - Large messages (≥1MB): Saved as `.eml` files with hash-based filenames
  
- **Data Directory**: `/Volumes/storage/save/michaelv/mailstore/msgs/{username}`

### Deduplication

The script employs multiple deduplication strategies:
1. Folder + UID matching
2. Message-ID header matching
3. SHA3-512 hash of raw message content
4. Filename matching for large messages

## Examples

### Export all messages from Gmail
```bash
python3 movemail.py -u john@gmail.com -e imap.gmail.com
```

### Export recent messages (past week)
```bash
python3 movemail.py -u john@gmail.com -e imap.gmail.com --week
```

### Import messages to new server
```bash
python3 movemail.py -u john@gmail.com -i mail.newserver.com
```

### Import recent messages only
```bash
python3 movemail.py -u john@gmail.com -i mail.newserver.com --month
```

## Output Files

- `failures_{username}.txt`: Log of failed operations and generated message IDs
- Message files in data directory (for large messages)

## Security Notes

- Passwords are prompted securely (not stored or logged)
- Usernames are sanitized for filesystem safety
- Raw message content is preserved exactly as received
- No modification of original server content during export

## Error Handling

The script includes comprehensive error handling for:
- Missing message IDs (generates synthetic ones)
- Unicode encoding issues
- Network connectivity problems  
- Duplicate message detection
- Folder creation failures
- Large message file conflicts

Progress is displayed in real-time with message counts and folder status updates. Use Ctrl+C for graceful shutdown with summary statistics.

## Implementation detail

AI (ChatGPT) was used to assist in writing database queries and some python library API calls. The rest of the code was written by hand using iterative development on live servers.

Not shown: index structure of mongoDB to facilitate efficient operation with this app. Guidelines: index the things
we query -- use compounds indexes where it makes sense; only index what's necessary -- do not over-index because
indexes can slow down writes.

AI (Claude Code) was used to generate the README based on guided prompts and analysis of the code.
