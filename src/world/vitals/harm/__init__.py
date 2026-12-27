"""Every way a character is hurt (#5691).

``services.deal_harm(sheet, harm)`` is the one doorway: a new rule about being hurt goes in this
package and reaches every harm. ``types`` holds the values and imports no services, so any
module may build a ``Harm``. ``injuries`` rolls the wound, the death check and the knockout.
"""
