#! /usr/local/bin/python3

import sys, os, re, getpass, signal, uuid, email, hashlib, argparse, datetime

from imap_tools import MailBox, MailBoxFolderManager, MailBoxTls, MailMessage, AND, UidRange, H

from pymongo import MongoClient


DATA_FILE_PATH = '/Volumes/storage/save/michaelv/mailstore/msgs'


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
        self.folders[folder.path] = folder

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
    def __init__(self, msgID, folder, err):
        self.msgID = msgID
        self.folder = folder
        self.err = err

failures = [ ]


RE_UID = re.compile("[(]UID +(\d+)")

def parseUID(data):
    groups = RE_UID.search(data)
    if groups:
        uid = groups.group(1)
        return uid
    raise f"Unable to parse UID string '{data}'"


RE_ADDRHOST = re.compile("([^@]+)@([^>]+)")

def getMessageID(msg):
    if 'message-id' not in msg.headers:
        fromname = ""
        fromhost = ""
        if msg.from_:
            groups = RE_ADDRHOST.match(msg.from_)
            if groups:
                fromname = groups.group(1)
                fromhost = groups.group(2)

        subjstr = f"{msg.date:%Y%m%d_%H%M%S} {fromname} {msg.subject}"
        subjhash = hashlib.sha1(subjstr.encode()).hexdigest()
        messageid = f"<{subjhash}@{fromhost}>"

        msg.headers['message-id'] = messageid
        print(f"\tgenerated message ID: {messageid}")

        return messageid, True
    
    messageid = msg.headers['message-id'][0].strip()
    return messageid, False


def summarize():
    print("\n\n------------")
    for failure in failures:
        print(f"{failure.folder}: {failure.msgID} {failure.err}")
    print(f"Failures: {len(failures)}")
    print(f"messages: {message_count}")


def ctrlcHandler(sig, frame):
    summarize()
    print("------------\n\n")


def safeUsername(user):
    safe = user.replace('@', '_').replace('$', '_').replace('.', '_')
    return safe.lower()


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
userpass = getpass.getpass()


safe_username = safeUsername(username)
DATA_FILE_PATH = f"{DATA_FILE_PATH}/{safe_username}"

# Connect to MongoDB
database_name = f"email_{safe_username}"
client = MongoClient()
db = client[database_name]
email_collection = db['mail']
folder_collection = db['folder']


#signal.signal(signal.SIGINT, ctrlcHandler)


#----------------------------------------------------------------------------
#
# export mail FROM mail server TO database
#

if args.exportserver:
    mailServer = args.exportserver

    print(f"EXPORT mail server: {mailServer}, username: {username}")

    global message_count
    message_count = 0

    if args.month:
        lastMonth = datetime.datetime.now() - datetime.timedelta(days=31)
        query = AND(date_gte=lastMonth.date())
    elif args.week:
        lastWeek = datetime.datetime.now() - datetime.timedelta(weeks=1)
        query = AND(date_gte=lastWeek.date())
    else:
        query = AND(all=True)

    with MailBox(mailServer).login(username, userpass) as mailbox:
        for f in mailbox.folder.list():
            print(f)

            mf = MailFolder(f.delim, f.name)
            mailFolders.add(mf)

        for folderName in mailFolders.folders:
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
                        'flags': ''
                    }
                    result = folder_collection.insert_one(folder_doc)
                    folder.dbID = result.inserted_id
                    print(f"\tFolder insert result: {result}")

            if folder.path.lower() in [ 'deleted messages', 'trash', 'ads', 'web forms' ]:
                print(f"Skipping folder {folder.path}")
                continue

            for msg in mailbox.fetch(query):
                print(f"Msg UID: {msg.uid}, folder: {folder.path}, date: {msg.date}, subj: '{msg.subject}', len: {len(msg.text or msg.html)}")

                messageid, created = getMessageID(msg)
                print(f"\tmessage-id: {messageid}")
                if created:
                    failures.append(Failure(msg.uid, folder.fullPath(), f"Created missing message ID, {messageid}"))

                # find by message-id
                msg_rec = email_collection.find_one({ 'message-id': messageid })
                if msg_rec:
                    print(f"\tExisting record found: {msg_rec['_id']} (by message-id)")
                    #if folder.path != msg_rec['folder_name']:
                    #    print(f"\t\tFolder mismatch: {folder.path}, {msg_rec['folder_name']}")
                    #    failures.append(Failure(msg.uid, folder.fullPath(), f"Mismatch folder name: {msg_rec['folder_name']}"))
                    #if msg.uid != msg_rec['source_uid']:
                    #    print(f"\t\tSource UID mismatch: {msg.uid}, {msg_rec['source_uid']}")
                    #    print(f"mail record headers: {msg.headers}")
                    #    print(f"database record headers: {msg_rec['folder_name']} {msg_rec['source_uid']} {msg_rec['date']} {msg_rec['from']} {msg_rec['subject']}")
                    #    failures.append(Failure(msg.uid, folder.fullPath(), f"Mismatch UID: {msg_rec['source_uid']}"))
                else:
                    # if that didn't work, try folder/uid
                    msg_rec = email_collection.find_one({ 'folder_name': folder.path, 'source_uid': msg.uid })
                    if msg_rec:
                        print(f"\tExisting record found: {msg_rec['_id']} (by folder/uid)")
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
                            'date': msg.date,
                            'subject': msg.subject
                        }

                        try:
                            raw_msg = msg.obj.as_bytes()
                        except UnicodeEncodeError:
                            raw_msg = str(msg.obj).encode(errors="backslashreplace")
                        if len(raw_msg) > 1 * 1024 * 1024:
                            # large message and/or attachments; save to file
                            filestr = f"{messageid} {msg.date:%Y%m%d_%H%M%S}"
                            filename = f"{hashlib.sha1(filestr.encode()).hexdigest()}.eml"
                            filepath = f"{DATA_FILE_PATH}/{filename}"

                            if os.path.exists(filepath):
                                print(f"\tFilename conflict with existing file")
                                failures.append(Failure(msg.uid, folder.fullPath(), f"Filename conflict {filename}"))

                            f = open(filepath, "wb")
                            f.write(raw_msg)
                            f.close()

                            msg_doc['message_file'] = filename
                        else:
                            msg_doc['raw_message'] = raw_msg

                        result = email_collection.insert_one(msg_doc)
                        #print(f"\tInsert result: {result}")

                message_count += 1

    summarize()

mailFolders.clear()


#----------------------------------------------------------------------------
#
# import mail TO mail server FROM database
#

RE_NEW_UID = re.compile('^\[ *(\w+) +(\d+) +(\d+) *\]')

if args.importserver:
    mailServer = args.importserver

    print(f"IMPORT mail server: {mailServer}, username: {username}")

    message_count = 0
    message_count_inserted = 0

    if args.month:
        lastMonth = datetime.datetime.now() - datetime.timedelta(days=31)
        query = { "date": {"$gt": lastMonth} }
    elif args.week:
        lastWeek = datetime.datetime.now() - datetime.timedelta(weeks=1)
        query = { "date": {"$gt": lastWeek} }
    else:
        query = { }

    with MailBox(mailServer).login(username, userpass) as mailbox:
        folder_manager = MailBoxFolderManager(mailbox)

        for f in mailbox.folder.list():
            print(f)

            mf = MailFolder(f.delim, f.name)
            mailFolders.add(mf)

        messages = email_collection.find(query)
        for db_msg in messages:
            #if message_count >= 10:
            #    print(f"aborting export at {message_count} messages")
            #    sys.exit(0)

            folder_name = db_msg['folder_name']

            messageid = db_msg['message-id'].strip()
            print(f"({message_count})", db_msg['folder_name'], db_msg['source_uid'], messageid, db_msg['subject'])

            if 'dest_uid' in db_msg:
                print(f"\tmessage already exists on server")
                message_count += 1
                continue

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

            """ deprecated:
            found_on_server = False
            if 'dest_uid' in db_msg:
                dest_uid = db_msg['dest_uid']

                criteria = AND(uid=dest_uid)
                find_msgs = mailbox.fetch(criteria, headers_only=True)

                found_on_server = False
                for find_msg in find_msgs:
                    print(f"\tfound dest UID: {find_msg.uid}, src UID: {db_msg['source_uid']}, message-id {find_msg.headers['message-id']} (by dest_uid)")
                    found_on_server = True
                    break

            if not found_on_server:
                criteria = AND(header=H('Message-ID', messageid))
                find_msgs = mailbox.fetch(criteria, headers_only=True)

                for find_msg in find_msgs:
                    print(f"\tfound UID: {find_msg.uid}, message-id {find_msg.headers['message-id']} (by message-id)")
                    # found a message with this message-id
                    found_on_server = True
                    break

            if found_on_server:
                print(f"\tmessage already exists on server")
                message_count += 1
                continue
            """

            if 'message_file' in db_msg:
                print(f"\treading message from {db_msg['message_file']}")
                filepath = f"{DATA_FILE_PATH}/{db_msg['message_file']}"
                msg_file = open(filepath, "rb")
                msg_bytes = msg_file.read()
                msg_file.close()

                msg = MailMessage.from_bytes(msg_bytes)
            else:
                msg = MailMessage.from_bytes(db_msg['raw_message'])

            print(f"\t Msg folder: {folder_name}, date: {msg.date}, subj: '{msg.subject}', len: {len(msg.text or msg.html)}")

            print(f"\tcreating message on server")
            result_data = mailbox.append(folder=folder_name, message=msg)
            result = result_data[1][0].decode()
            groups = RE_NEW_UID.match(result)
            new_uid = groups.group(3)

            email_collection.update_one({ '_id': db_msg['_id']}, { "$set": { 'dest_uid': new_uid } })
            message_count_inserted += 1

            message_count += 1

    summarize()
    print(f"messages inserted: {message_count_inserted}")

