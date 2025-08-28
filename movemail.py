#! /usr/local/bin/python3

import sys, os, re, getpass, signal, uuid, email, hashlib, argparse, datetime, imaplib

from imap_tools import MailBox, MailBoxFolderManager, MailBoxTls, MailMessage, AND, UidRange, H

from pymongo import MongoClient


DATA_FILE_PATH = '/Volumes/storage/save/michaelv/mailstore/msgs'

# Configuration constants
MAX_MESSAGE_SIZE_BYTES = 1 * 1024 * 1024  # 1MB threshold for storing messages as files vs database
SKIP_FOLDERS = ['deleted messages', 'trash', 'junk', 'ads', 'web forms', 'inbox/archive', 'recoverable items']
MAIL_COLLECTION_NAME = 'mail'
FOLDER_COLLECTION_NAME = 'folder'

# Regex patterns
RE_UID = re.compile("[(]UID +(\d+)")
RE_ADDRHOST = re.compile("([^@]+)@([^>]+)")
RE_NEW_UID = re.compile('^\[ *(\w+) +(\d+) +(\d+) *\]')


class MailFolder:
    def __init__(self, root, path):
        self.root = root
        self.path = path
        self.dbID = None
        self.msgIDs = [ ]
    
    def fullPath(self):
        root = self.root
        if not root.endswith('/'):
            root.append('/')
        return root + self.path


class MailFolders:
    def __init__(self):
        self.folders = { }

    def add(self, folder):
        self.folders[folder.path.lower()] = folder

    def clear(self):
        self.folders.clear()

    def find(self, folder_name):
        search_folder_name = folder_name.lower()
        for k in self.folders.keys():
            search_key = k.lower()
            if search_key == search_folder_name:
                return self.folders[k]
        return None

mailFolders = MailFolders()


class Failure:
    outfile = None

    def __init__(self, msgID, folder, err):
        self.msgID = msgID
        self.folder = folder
        self.err = err

        print(f"{self.folder}: {self.msgID} {self.err}", file=Failure.outfile)

failures = [ ]


def parseUID(data):
    groups = RE_UID.search(data)
    if groups:
        uid = groups.group(1)
        return uid
    raise f"Unable to parse UID string '{data}'"


def getMessageID(msg):
    if 'message-id' not in msg.headers:
        fromname = ""
        fromaddr = ""
        fromhost = ""
        if msg.from_values:
            fromname = msg.from_values.name
            fromemail = msg.from_values.email
            groups = RE_ADDRHOST.match(fromemail)
            if groups:
                fromaddr = groups.group(1)
                fromhost = groups.group(2)

        subjstr = f"{msg.date:%Y%m%d_%H%M%S} {fromname} {fromaddr} {msg.subject}"
        subjhash = hashlib.sha1(subjstr.encode()).hexdigest()
        messageid = f"<{subjhash}@{fromhost}>"

        msg.headers['message-id'] = messageid
        print(f"\tgenerated message ID: {messageid} from {subjstr}@{fromhost}")
        failures.append(Failure(msg.uid, 'NA', f"Created missing message ID, {messageid} from '{fromname}' '{subjstr}@{fromhost}'"))

        if not fromname or not msg.subject or not msg.date or not subjhash or not fromaddr or not fromhost:
            failures.append(Failure(msg.uid, 'NA', f"Not enough information to create message ID"))
            return None, True

        return messageid, True
    
    messageid = msg.headers['message-id'][0].strip()
    return messageid, False


def summarize():
    print("\n\n------------")
    for failure in failures:
        print(f"{failure.folder}: {failure.msgID} {failure.err}")
    print(f"Failures: {len(failures)}")
    print(f"messages seen: {message_count}")
    print(f"duplicates: {message_count_dup}")
    print(f"moved (large): {message_count_file}")
    print(f"moved (small): {message_count_db}")


def ctrlcHandler(sig, frame):
    summarize()
    print("------------\n\n")
    sys.exit(0)


def safeUsername(user):
    safe = user.replace('@', '_').replace('$', '_').replace('.', '_')
    return safe.lower()


def printMailMsg(msg, folder):
    print(f"\t\tUID: {msg.uid}, folder: {folder}, date: {msg.date}, from: {msg.from_}, subj: '{msg.subject}'")

def printDBMsg(msg, folder):
    print(f"\t\tUID: {msg['source_uid']}, folder: {folder}, date: {msg['date']}, from: {msg['from']}, subj: '{msg['subject']}'")


#----------------------------------------------------------------------------
#
# main
#

args = None

def parseArgs():
    parser = argparse.ArgumentParser(description="IMAP4 mail exporter/importer")
    parser.add_argument("-e", "--exportserver", help="Mail server IP or hostname from which to export mail; mail will be stored in local database")
    parser.add_argument("-i", "--importserver", help="Mail server IP or hostname to import mail into; mail will be retrieved from local database")
    parser.add_argument("-u", "--user", help="Username of mailbox user", required=True)
    parser.add_argument("-w", "--week", help="Get mail from the past week", action="store_true")
    parser.add_argument("-m", "--month", help="Get mail from the past month", action="store_true")

    global args
    args = parser.parse_args()

    if not args.exportserver and not args.importserver:
        print("Export server or import server must be specified")
        parser.print_help()
        sys.exit(1)
    
    if args.month:
        print("Querying records from the past 31 days")
    if args.week:
        print("Querying records from the past week")
        if args.month:
            print("week and month arguments are mutually exclusive")
            sys.exit(1)

parseArgs()

username = args.user
safe_username = safeUsername(username)
DATA_FILE_PATH = f"{DATA_FILE_PATH}/{safe_username}"
Failure.outfile = open(f"./failures_{safe_username}.txt", "wt")

# Connect to MongoDB
database_name = f"email_{safe_username}"
client = MongoClient()
db = client[database_name]
email_collection = db[MAIL_COLLECTION_NAME]
folder_collection = db[FOLDER_COLLECTION_NAME]


signal.signal(signal.SIGINT, ctrlcHandler)


#----------------------------------------------------------------------------
#
# export mail FROM mail server TO database
#

if args.exportserver:
    mailServer = args.exportserver

    print(f"EXPORT mail server: {mailServer}, username: {username}")

    global message_count
    message_count = 0
    message_count_dup = 0
    message_count_file = 0
    message_count_db = 0

    if args.month:
        lastMonth = datetime.datetime.now() - datetime.timedelta(days=31)
        query = AND(date_gte=lastMonth.date())
    elif args.week:
        lastWeek = datetime.datetime.now() - datetime.timedelta(weeks=1)
        query = AND(date_gte=lastWeek.date())
    else:
        query = AND(all=True)

    userpass = getpass.getpass()
    with MailBox(mailServer).login(username, userpass) as mailbox:
        for f in mailbox.folder.list():
            print(f)

            mf = MailFolder(f.delim, f.name)
            mailFolders.add(mf)

        folderNames = list(mailFolders.folders.keys())
        # make sure inbox comes first
        folderNames.remove('inbox')
        folderNames.insert(0, 'inbox')

        for folderName in folderNames:
            folder = mailFolders.folders[folderName]
            mailbox.folder.set(folder.path)
            stat = mailbox.folder.status()
            print(f"{folder.path}: {stat}")

            if not folder.dbID:
                result = folder_collection.find_one({ 'name': folder.path })
                print(f"\tFolder find result: {result}")
                if result:
                    folder.dbID = result['_id']
                else:
                    folder_doc = {
                        'name': folder.path,
                        'delim': folder.root,
                        'flags': '',
                        'last_source_uid': 0
                    }
                    result = folder_collection.insert_one(folder_doc)
                    folder.dbID = result.inserted_id
                    print(f"\tFolder insert result: {result}")
            
            start_uid = 0
            thisquery = query
            if 'last_source_uid' in result:
                start_uid = int(result['last_source_uid'])
            if start_uid > 0:
                print(f"Starting UID for {folder.path}: {start_uid}")
                thisquery = AND(query, uid=UidRange(start_uid, '*'))

            if folder.path.lower() in SKIP_FOLDERS:
                print(f"Skipping folder {folder.path}")
                continue

            for msg in mailbox.fetch(thisquery, mark_seen=False):
                if int(msg.uid) <= start_uid:
                    print('.', end='', flush=True)
                    continue

                print(f"Msg UID: {msg.uid}, folder: {folder.path}, date: {msg.date}, subj: '{msg.subject}', len: {len(msg.text or msg.html)}")

                messageid, created = getMessageID(msg)
                if not messageid:
                    # message does not contain enough information to uniquely identify it
                    # could be a mal-formed message
                    continue

                print(f"\tmessage-id: {messageid}")
                if created:
                    failures.append(Failure(msg.uid, folder.fullPath(), f"Created missing message ID, {messageid}"))

                is_dup = False
                msg_rec = email_collection.find_one({ 'folder_name': folder.path, 'source_uid': msg.uid })
                if msg_rec:
                    print(f"\tExisting record found: {msg_rec['_id']} (by folder/uid)")
                    #printMailMsg(msg, folder.path)
                    #printDBMsg(msg_rec, folder.path)
                    is_dup = True
                else:
                    # no folder/UID match; check other fields for duplicate
                    msg_dup = email_collection.find_one({ 'message-id': messageid })
                    if msg_dup:
                        # found a duplicate by message-id; check other fields for true dup
                        printMailMsg(msg, folder.path)
                        printDBMsg(msg_dup, folder.path)
                        if msg_dup['date'] == msg.date and msg_dup['subject'] == msg.subject and msg_dup['from']['email'] == msg.from_:
                            print(f"\tExisting record found: {msg_dup['_id']} (by message-id)")
                            is_dup = True

                if not is_dup:
                    try:
                        raw_msg = msg.obj.as_bytes()
                    except UnicodeEncodeError:
                        raw_msg = str(msg.obj).encode(errors="backslashreplace")
                    msg_hash = hashlib.sha3_512(raw_msg).hexdigest()
                    msg_rec = email_collection.find_one({ 'msg_hash': msg_hash })
                    if msg_rec and not is_dup:
                        print(f"\tExisting record found: {msg_rec['_id']} (by message hash) {msg_hash}")
                        printMailMsg(msg, folder.path)
                        printDBMsg(msg_rec, folder.path)
                        is_dup = True

                if is_dup:
                    message_count_dup += 1
                    message_count += 1

                    # update last seen UID on folder
                    result = folder_collection.update_one({ '_id': folder.dbID }, { '$set': {'last_source_uid': int(msg.uid)} })
                    # ignore result...

                    continue
                else:
                    from_addr = { }
                    if msg.from_values:
                        from_addr['name'] = msg.from_values.name
                        from_addr['email'] = msg.from_values.email

                    to_addrs = [ ]
                    for toaddr in msg.to_values:
                        to_addrs.append({ 'name': toaddr.name, 'email': toaddr.email })

                    msg_doc = {
                        'folder_name': folder.path,
                        'source_uid': msg.uid,
                        'message-id': messageid,
                        'from': from_addr,
                        'to': to_addrs,
                        'date': msg.date.astimezone(tz=datetime.timezone.utc),
                        'subject': msg.subject,
                        'flags': msg.flags,
                        'msg_hash': msg_hash
                    }

                    if len(raw_msg) > MAX_MESSAGE_SIZE_BYTES:
                        # large message and/or attachments; save to file
                        filename = f"{msg_hash}.eml"
                        filepath = f"{DATA_FILE_PATH}/{filename}"

                        if os.path.exists(filepath):
                            print(f"\tFilename conflict with existing file")
                            failures.append(Failure(msg.uid, folder.fullPath(), f"Filename conflict {filename}"))

                        f = open(filepath, "wb")
                        f.write(raw_msg)
                        f.close()

                        msg_doc['message_file'] = filename

                        msg_rec = email_collection.find_one({ 'message_file': filename })
                        if msg_rec:
                            print(f"\tExisting record found: {msg_rec['_id']} (by message filename)")
                            printMailMsg(msg, folder.path)
                            printDBMsg(msg_rec, folder.path)
                            is_dup = True
                            message_count_dup += 1
                            message_count += 1
                            continue

                        message_count_file += 1
                    else:
                        msg_doc['raw_message'] = raw_msg
                        message_count_db += 1

                    result = email_collection.insert_one(msg_doc)
                    #print(f"\tInsert result: {result}")

                    # update last seen UID on folder
                    result = folder_collection.update_one({ '_id': folder.dbID }, { '$set': {'last_source_uid': int(msg.uid)} })
                    # ignore result...

                message_count += 1

    summarize()

mailFolders.clear()


#----------------------------------------------------------------------------
#
# import mail TO mail server FROM database
#

if args.importserver:
    mailServer = args.importserver

    print(f"IMPORT mail server: {mailServer}, username: {username}")

    message_count = 0
    message_count_inserted = 0
    message_count_dup = 0
    message_count_db = 0
    message_count_file = 0
    last_folder_name = ""

    #query = { 'dest_uid': { '$exists': False, '$ne': [] } }
    query = { '$or': [ { 'dest_uid': { '$exists': False } }, { 'dest_uid': "" }, { 'dest_uid': 0 } ] }
    if args.month:
        lastMonth = datetime.datetime.now() - datetime.timedelta(days=31)
        query["date"] = {"$gt": lastMonth}
    elif args.week:
        lastWeek = datetime.datetime.now() - datetime.timedelta(weeks=1)
        query["date"] = {"$gt": lastWeek}

    userpass = getpass.getpass()
    with MailBox(mailServer).login(username, userpass) as mailbox:
        folder_manager = MailBoxFolderManager(mailbox)

        for f in mailbox.folder.list():
            print(f)

            mf = MailFolder(f.delim, f.name)
            mailFolders.add(mf)

        messages = email_collection.find(query)
        for db_msg in messages:
            folder_name = db_msg['folder_name']

            messageid = db_msg['message-id'].strip()
            print(f"({message_count})", db_msg['folder_name'], db_msg['source_uid'], messageid, db_msg['subject'])

            if 'dest_uid' in db_msg:
                print(f"\tmessage already exists on server")
                message_count += 1
                message_count_dup += 1
                continue

            if folder_name != last_folder_name:
                last_folder_name = folder_name
                mail_folder = mailFolders.find(folder_name)
                if not mail_folder:
                    print(f"'{folder_name}' not found on mail server; creating")

                    folder_parts = folder_name.split('/')
                    current_path = ''

                    for part in folder_parts:
                        current_path = f"{current_path}/{part}" if current_path else part  # Build the current path

                        if not mailFolders.find(current_path):
                            folder_manager.create(current_path)
                            print(f"Created folder: '{current_path}'")
                            mailFolders.add(MailFolder('/', current_path))

                mailbox.folder.set(folder_name)
                stat = mailbox.folder.status()
                print(f"{folder_name}: {stat}")

            if 'message_file' in db_msg:
                print(f"\treading message from {db_msg['message_file']}")
                message_count_file += 1
                filepath = f"{DATA_FILE_PATH}/{db_msg['message_file']}"
                msg_file = open(filepath, "rb")
                msg_bytes = msg_file.read()
                msg_file.close()

                msg = MailMessage.from_bytes(msg_bytes)
            else:
                message_count_db += 1
                msg = MailMessage.from_bytes(db_msg['raw_message'])
            
            date_aware = msg.date.astimezone(tz=datetime.timezone.utc)

            print(f"\t Msg folder: {folder_name}, date: {date_aware}, subj: '{msg.subject}', len: {len(msg.text or msg.html)}")

            print(f"\tcreating message on server")
            try:
                flags = db_msg['flags']
                if "\\Recent" in flags:
                    flags.remove("\\Recent")

                result_data = mailbox.append(folder=folder_name, message=msg, dt=date_aware, flag_set=flags)
            except UnicodeEncodeError as e:
                print(f"Exception saving message: {e}")
                failures.append(Failure(db_msg['source_uid'], folder_name,
                    f"Unicode encode exception saving message to mail server: {e}: '{msg.subject}'"))
                message_count += 1
                continue
            except:
                print(f"flags: {db_msg['flags']}")
                raise

            result = result_data[1][0].decode()
            groups = RE_NEW_UID.match(result)
            new_uid = groups.group(3)

            email_collection.update_one({ '_id': db_msg['_id']}, { "$set": { 'dest_uid': new_uid } })
            message_count_inserted += 1

            message_count += 1

    summarize()
    print(f"messages inserted: {message_count_inserted}")

