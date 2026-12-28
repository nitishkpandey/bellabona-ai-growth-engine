from django.apps import AppConfig


class CrmConfig(AppConfig):
    name = "crm"
    verbose_name = "Growth engine CRM"

    def ready(self):
        from . import contacts

        contacts.connect()
