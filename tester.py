#! /usr/local/bin/python3

import sys, getpass

from imap_tools import MailBox, MailMessage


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

with MailBox(mailServer).login(username, getpass.getpass()) as mailbox:
    for f in mailbox.folder.list():
        print(f)

        mailbox.folder.set(f.name)
        stat = mailbox.folder.status()
        print(f"\t{stat}")

    mailbox.folder.set("INBOX")
    for msg in mailbox.fetch():
        print(f"Msg UID: {msg.uid}, date: {msg.date}, subj: '{msg.subject}', len: {len(msg.text or msg.html)}")

        msgID = msg.headers['message-id']
        print(f"\t{msg.from_}; {msgID}")

        if msg.attachments:
            print("\t\thas attachments")

        for att in msg.attachments:
            print(f"\t\tattachement: {att.content_type}")
