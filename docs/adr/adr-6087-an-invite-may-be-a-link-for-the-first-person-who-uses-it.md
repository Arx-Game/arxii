# An invite may be a link for the first person who uses it

ADR-0208 tied every account invite to an email address, so that a link could not be passed on
and staff knew who had been let in. In practice staff had to ask each person which address
they would use and type it in before they could invite them. An invite may now have no address.
It is a link staff send in a direct message, and it admits the first person to sign up with
it. That person still gives an address of their own and verifies it. The owner accepts that a
link can be passed on, because it lets in one person whoever that is. The record of who let
whom in stays: the invite holds who issued it, a note and the account it made. One link must
then never make two accounts, so signup uses the invite up in the database in the same
transaction that makes the account. The address used to be what prevented that.
Signing up through Google, Discord or Facebook does not use an invite up, so it is refused
while registration is closed. A link that
several people can use was not built: nobody asked for it, and it would admit an unknown number.

> Status: accepted · Source: issue #6087, owner 2026-12-29 · Amends ADR-0208
