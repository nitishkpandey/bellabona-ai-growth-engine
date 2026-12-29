from django import template

from planning.report import count, euro
from planning.wording import say

register = template.Library()
register.filter("euro", euro)
register.filter("count", count)
register.filter("say", say)
register.simple_tag(say, name="say")
