#! /usr/local/bin/python3

import sys, os, re, getpass, signal, uuid, email, hashlib

from imap_tools import MailBox, MailBoxTls, MailMessage, AND, UidRange, H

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
        self.folders[folder.fullPath()] = folder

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
    
    messageid = msg.headers['message-id']
    return messageid, False


def summarize():
    print("\n\n------------")
    for failure in failures:
        print(f"{failure.folder}: {failure.msgID} {failure.err}")
    print(f"Failures: {len(failures)}")
    print(f"messages: {messages}")


def ctrlcHandler(sig, frame):
    summarize()
    print("------------\n\n")


#----------------------------------------------------------------------------
#
# main
#

signal.signal(signal.SIGINT, ctrlcHandler)

RE_MAILBOX = re.compile("""[(]([^)]+)[)]\s*"?([\w/]+)"?\s+(.+)""")

if len(sys.argv) < 2:
    print(f"Invalid number of args: {len(sys.argv) - 1}")
    print(f"usage: {sys.argv[0]} <mail-server> <username>")
    sys.exit(1)

mailServer = sys.argv[1]
if len(sys.argv) > 2:
    username = sys.argv[2]
else:
    username = getpass.getuser()

print(f"mail server: {mailServer}, username: {username}")

# Connect to MongoDB
client = MongoClient()
db = client['email']
email_collection = db['mail']
folder_collection = db['folder']

messages = 0

with MailBox(mailServer).login(username, getpass.getpass()) as mailbox:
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

        if folder.path in [ 'Deleted Messages', 'Ads', 'Web Forms' ]:
            print(f"Skipping folder {folder.path}")
            continue

        for msg in mailbox.fetch():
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

                    raw_msg = msg.obj.as_bytes()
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

            messages += 1


summarize()
