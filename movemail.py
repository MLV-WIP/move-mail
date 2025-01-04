#! /usr/local/bin/python3

import sys, re, getpass, signal, uuid, email

import imaplib
imaplib._MAXLINE = 10000000


class MailFolder:
    def __init__(self, root, path):
        self.root = root
        self.path = path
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
    messageid = msg.get("message-id")
    if messageid:
        return messageid, False

    fromhost = ""
    fromaddr = msg.get("from")
    if fromaddr:
        name, emailaddr = email.utils.parseaddr(fromaddr)
        groups = RE_ADDRHOST.match(emailaddr)
        if groups:
            fromhost = groups.group(2)

    if fromhost:
        messageid = f"<{uuid.uuid4()}@{fromhost}>"
    else:
        messageid = f"<{uuid.uuid4()}>"

    msg.add_header("message-id", messageid)
    print(f"\tgenerated message ID: {messageid}")

    return messageid, True


def finish():
    print("\n\n------------")
    for failure in failures:
        print(f"{failure.folder}: {failure.msgID} {failure.err}")
    print(f"Failures: {len(failures)}")
    print(f"messages: {messages}")


def ctrlcHandler(sig, frame):
    finish()
    sys.exit(0)


#----------------------------------------------------------------------------
#
# main
#

signal.signal(signal.SIGINT, ctrlcHandler)

RE_MAILBOX = re.compile("""[(]([^)]+)[)]\s*"?([\w/]+)"?\s+(.+)""")

if len(sys.argv) < 2:
    print(f"Invalid number of args: {len(sys.argv) - 1}")
    sys.exit(1)

mailServer = sys.argv[1]
if len(sys.argv) > 2:
    username = sys.argv[2]
else:
    username = getpass.getuser()

print(f"mail server: {mailServer}, username: {username}")

M = imaplib.IMAP4_SSL(host=mailServer)
M.login(username, getpass.getpass())

status, data = M.list()
print(status)

if status != "OK":
    print("Error listing mailboxes")
    sys.exit(1)

for mailbox in data:
    m = mailbox.decode("utf-8")
    groups = RE_MAILBOX.match(m)
    if groups:
        control = groups.group(1)
        mailboxRoot = groups.group(2)
        mailboxPath = groups.group(3)

        mf = MailFolder(mailboxRoot, mailboxPath)
        mailFolders.add(mf)

messages = 0

for folderName in mailFolders.folders:
    folder = mailFolders.folders[folderName]
    resp, data = M.select(folder.path)
    if resp != "OK":
        print(f"Error selecting mailbox {folderName}")
        continue
    print(f"{folder.path}: {data}")

    resp, data = M.search(None, 'ALL')
    print(f"search {resp}: {folder.path}")
    if resp != "OK":
        print(f"Error searching mailbox {folderName}")
        continue

    msgs = data[0].decode("utf-8")
    if msgs:
        msgIDset = set()
        for msgID in msgs.split(' '):
            # convert text message IDs to ints
            msgIDset.add(int(msgID))
        folder.msgIDs = sorted(msgIDset)
    
    msg = ""
    for msgID in folder.msgIDs:
        resp, data = M.fetch(str(msgID), '(RFC822 UID)')
        uid = parseUID(data[0][0].decode("utf-8"))
        print(f"{msgID} UID: {uid}")

        msg = email.message_from_bytes(data[0][1])
        if not isinstance(msg, email.message.Message):
            print("Incorrect mail type")
            failures += Failure(msgID, folder.fullPath(), f"Incorrect mail type: {type(msg)}")
            continue
        
        messageid, created = getMessageID(msg)
        print(f"\tmessage-id: {messageid}")
        if created:
            failures += Failure(msgID, folder.fullPath(), f"Created missing message ID, {messageid}")

        if msg.is_multipart():
            print("\tmultipart message")

            for part in msg.walk():
                if part.get_content_maintype() == 'multipart':
                    continue
                if part.get('Content-Disposition') is None:
                    continue

                filename = part.get_filename()
                content_type = part.get_content_type()

                print(f"\tpart type: {content_type}")
                if filename:
                    print(f"\t\tpart name: {filename}")

        """
        headers = parseHeaders(msg)
        if "from" in headers:
            fromaddr = headers["from"]
            print(f"{msgID} from: {fromaddr}")
        messageid = headers["message-id"]
        print(f"{msgID} message-id: {messageid}")
        if "date" not in headers:
            print(f"{msgID} date header missing:")
            print(f"-----\n{msg}\n-----");
            for h in headers:
                print(f"\t{h}: {headers[h]}")
        datehdr = headers["date"]
        print(f"{msgID} date: {datehdr}")
        """

        messages += 1

M.close()
M.logout()

finish()
