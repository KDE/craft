import os
import subprocess

from CraftCore import CraftCore
from Notifier.NotificationInterface import NotificationInterface


class NotifySend(NotificationInterface):
    def __init__(self):
        NotificationInterface.__init__(self, "NotifySend")
        self.icon = os.path.join(CraftCore.standardDirs.craftBin(), "data", "icons", "craftyBENDER.png")

    def notify(self, title, message, alertClass):
        try:
            notifySend = CraftCore.cache.findApplication("notify-send")
            if not notifySend:
                return
            command = [notifySend, "--app-name=Craft", f"--icon={self.icon}", "--", title, message]
            CraftCore.log.debug(command)
            subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=CraftCore.standardDirs.craftRoot(),
            )  # make sure that nothing is spawned in a build dir
        except Exception as e:
            CraftCore.log.debug(e)
            return
