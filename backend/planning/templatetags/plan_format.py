from django import template

from planning.report import count, euro

register = template.Library()
register.filter("euro", euro)
register.filter("count", count)
