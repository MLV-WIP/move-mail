#! /usr/local/bin/python3

import sys, re, getpass, time, uuid, threading

import imaplib
imaplib._MAXLINE = 10000000

threads = { }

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


RE_HEADER = re.compile("^([\w-]+):\s*(.+)$")
RE_HEADER_CONT = re.compile("^ +([^\s].*)$")
RE_FROMHOST_FANCY = re.compile("\<([^@]+)@([^>]+)\>")
RE_FROMHOST_SIMPLE = re.compile("^([\w\d._-]+)@([\w\d._-]+)$")

def parseHeaders(data):
    headers = { }
    headername = ""
    lines = data.splitlines(False)
    for line in lines:
        if not line: # body starts after double newline (empty line)
            break
        groups = RE_HEADER.match(line)
        if groups:
            headername = groups.group(1).lower()
            headers[headername] = groups.group(2)
        else:
            # continuation line?
            groups = RE_HEADER_CONT.match(line)
            if groups:
                # same header as last line
                headerval = headers[headername]
                headers[headername] = f"{headerval}\n{line}"

    fromsrc = ""
    if "from" in headers:
        fromaddr = headers["from"]
        groups = RE_FROMHOST_FANCY.search(fromaddr)
        if groups:
            fromsrc = groups.group(2)
        else:
            groups = RE_FROMHOST_SIMPLE.match(fromaddr)
            if groups:
                fromsrc = groups.group(2)

    if "message-id" not in headers:
        if fromsrc:
            messageid = f"<{uuid.uuid4()}@{fromsrc}>"
        else:
            messageid = f"<{uuid.uuid4()}>"
        headers["message-id"] = messageid
        print(f"\tmessage ID: {messageid}")

    return headers


#----------------------------------------------------------------------------
#
# main
#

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
        print(f"\n{msgID} UID: {uid}")
        #print(f"message: {len(data)} {len(data[0])}\n{data[1]}\n{data[0][0]}\n{data[0][1]}")
        try:
            msg = data[0][1].decode("utf-8", errors="backslashreplace")
        except UnicodeDecodeError:
            print(f"Can't UTF-8 decode message {folderName}: {msgID}")
            failures.append(Failure(msgID, folderName, "utf-8 decode"))
            time.sleep(1)

            try:
                msg = data[0][1].decode("utf-16", errors="backslashreplace")
                print(f"{msgID} UTF-16 succeeded")
            except UnicodeDecodeError:
                print(f"Can't UTF-16 decode message {folderName}: {msgID}")
                failures.append(Failure(msgID, folderName, "utf-16 decode"))
                time.sleep(1)

                try:
                    msg = data[0][1].decode("utf-32", errors="backslashreplace")
                    print(f"{msgID} UTF-32 succeeded")
                except UnicodeDecodeError:
                    print(f"Can't UTF-32 decode message {folderName}: {msgID}")
                    failures.append(Failure(msgID, folderName, "utf-32 decode"))
                    time.sleep(1)

                    continue
        #print(f"Message {msgID}\n{msg}\n")

        # TODO handle UTF-16 strings
        headers = parseHeaders(msg)
        #print(headers)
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
            sys.exit(-1)
        datehdr = headers["date"]
        print(f"{msgID} date: {datehdr}")
        #print(f"\t{len(headers)} headers")
        #for h in headers:
        #    print(f"\t{h}: {headers[h]}")

        #time.sleep(1)

        messages += 1

M.close()
M.logout()


for failure in failures:
    print(f"{failure.folder}: {failure.msgID} {failure.err}")
print(f"Failures: {len(failures)}")
print(f"messages: {messages}")
