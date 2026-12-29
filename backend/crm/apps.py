from django.apps import AppConfig


class CrmConfig(AppConfig):
    name = "crm"
    verbose_name = "Growth Engine CRM"

    def ready(self):
        from . import contacts

        contacts.connect()
