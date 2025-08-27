#! /usr/local/bin/python3

import sys, getpass, email

from imap_tools import MailBox, MailBoxTls, MailMessage, AND, UidRange, H


if len(sys.argv) < 2:
    print(f"Invalid number of args: {len(sys.argv) - 1}")
    sys.exit(1)

mailServer = sys.argv[1]
if len(sys.argv) > 2:
    username = sys.argv[2]
else:
    username = getpass.getuser()

print(f"mail server: {mailServer}, username: {username}")

with MailBox(mailServer).login(username, getpass.getpass(), initial_folder='INBOX') as mailbox:
    stat = mailbox.folder.status()
    print(stat)

    #for msg in mailbox.fetch():
    #    print(f"Msg UID: {msg.uid}, date: {msg.date}, subj: '{msg.subject}', len: {len(msg.text or msg.html)}")

    print()
    msgs = mailbox.fetch(AND(uid=UidRange(4)))
    #msgs = mailbox.fetch(AND(uid=UidRange(311)))
    for msg in msgs:
        print(f"Msg UID: {msg.uid}, date: {msg.date}, subj: '{msg.subject}', len: {len(msg.text or msg.html)}")

        b = msg.obj.as_bytes()
        f = open("mail4.eml", "wb")
        f.write(b)
        f.close()

        f2 = open("mail4.eml", "rb")
        b2 = f2.read()
        f2.close()

        msg2 = MailMessage.from_bytes(b2)
        print(f"Msg UID: {msg2.uid}, date: {msg2.date}, subj: '{msg2.subject}', len: {len(msg2.text or msg2.html)}")

        b3 = msg2.obj.as_bytes()
        f3 = open("mail4-2.eml", "wb")
        f3.write(b3)
        f3.close()

        break # there should only be one message

    print()
    msgs = mailbox.fetch(AND(header=H('Message-ID', '<13e-677c4780-3-1efb1ca0@179227631>')))
    #msgs = mailbox.fetch(AND(header=H('Message-ID', '<908eb5762c61340c748d43bde.bd3f24776c.20200821222928.5ea9a97a07.b706877e@mail66.suw13.rsgsv.net>')))
    for msg in msgs:
        print(f"Msg UID: {msg.uid}, date: {msg.date}, subj: '{msg.subject}', len: {len(msg.text or msg.html)}")

        newmsg = email.message_from_bytes(msg.obj.as_bytes())
        newmsg.replace_header("Subject", f"copy: {newmsg.get('Subject')}")
        result = mailbox.append(newmsg.as_bytes())
        print(result)
