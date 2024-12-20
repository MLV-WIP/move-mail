#! /usr/local/bin/python3

import sys, re, getpass, time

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


RE_HEADERS = re.compile("([\w-]+):\s*(.+)")

def parseHeaders(data):
    headers = { }
    lines = data.splitlines(False)
    for line in lines:
        if not line: # body starts after double newline (empty line)
            break
        groups = RE_HEADERS.match(line)
        if groups:
            headers[groups.group(1)] = groups.group(2)
    return headers


#restr = """[(](\\\\?(\S+)\s*)+[)]\s*"?([\w/]+)"?\s+(\S+)"""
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
#print(data)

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
    
    for msgID in folder.msgIDs:
        resp, data = M.fetch(str(msgID), '(RFC822)')
        msg = data[0][1].decode("utf-8")
        #print(f"Message {msgID}\n{msg}\n")

        headers = parseHeaders(msg)
        print(headers)

        time.sleep(1)

M.close()
M.logout()
