#! /usr/local/bin/python3

import sys, getpass, argparse

from imap_tools import MailBox, MailMessage


args = None

def parseArgs():
    parser = argparse.ArgumentParser(description="IMAP4 mail exporter/importer")
    parser.add_argument("-e", "--exportserver", help="Mail server IP or hostname from which to export mail; mail will be stored in local database")
    parser.add_argument("-i", "--importserver", help="Mail server IP or hostname to import mail into; mail will be retrieved from local database")
    parser.add_argument("-u", "--user", help="Username of mailbox user", required=True)

    global args
    args = parser.parse_args()

    if not args.exportserver and not args.importserver:
        print("Export server or import server must be specified")
        parser.print_help()
        sys.exit(1)

parseArgs()


if args.user:
    username = args.user
else:
    username = getpass.getuser()

for mailServer in [ args.exportserver, args.importserver ]:
    if not mailServer:
        continue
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
