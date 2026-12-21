"""
Factories for Evennia models.
"""

from allauth.account.models import EmailAddress, EmailConfirmation
from django.utils import timezone
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils import create
import factory

from evennia_extensions.models import (
    Media,
    PageBackground,
    PageBackgroundSlot,
    RoomDescVariant,
    RoomProfile,
)


class ObjectDBFactory(factory.django.DjangoModelFactory):
    """
    Factory for creating ObjectDB instances for testing.
    """

    class Meta:
        model = ObjectDB
        django_get_or_create = ("db_key",)

    db_key = factory.Sequence(lambda n: f"test_object_{n}")
    db_typeclass_path = "typeclasses.objects.Object"

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        """
        Use Evennia's create_object to properly set up the object.
        """
        # Remove any fields that aren't valid for create_object
        kwargs.pop("_using", None)
        kwargs.pop("_quantity", None)

        key = kwargs.pop("db_key")
        typeclass = kwargs.pop("db_typeclass_path")
        home = kwargs.pop("db_home", None) or kwargs.pop("home", None)
        if not home:
            kwargs["nohome"] = True

        return create.create_object(typeclass=typeclass, key=key, home=home, **kwargs)

    @classmethod
    def _setup_next_sequence(cls):
        """
        Start sequence at 1 for better test readability.
        """
        return 1


class AccountFactory(factory.django.DjangoModelFactory):
    """
    Factory for creating AccountDB instances for testing.
    """

    class Meta:
        model = AccountDB
        django_get_or_create = ("username",)

    username = factory.Sequence(lambda n: f"test_user_{n}")
    email = factory.LazyAttribute(lambda obj: f"{obj.username}@example.com")

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        """
        Use Evennia's create_account to properly set up the account.
        """
        # Remove any fields that aren't valid for create_account
        kwargs.pop("_using", None)
        kwargs.pop("_quantity", None)

        # Handle is_staff separately as it's not a create_account parameter
        is_staff = kwargs.pop("is_staff", False)

        username = kwargs.pop("username")
        email = kwargs.pop("email", f"{username}@example.com")
        password = kwargs.pop("password", "testpassword123")

        account = create.create_account(username, email, password, **kwargs)

        # Set is_staff after account creation
        if is_staff:
            account.is_staff = True
            account.save()

        return account

    @classmethod
    def _setup_next_sequence(cls):
        """
        Start sequence at 1 for better test readability.
        """
        return 1


class CharacterFactory(ObjectDBFactory):
    """
    Factory for creating Character objects for testing.
    """

    db_key = factory.Sequence(lambda n: f"TestChar_{n}")
    db_typeclass_path = "typeclasses.characters.Character"

    @classmethod
    def _setup_next_sequence(cls):
        """
        Start sequence at 1 for better test readability.
        """
        return 1


class RoomFactory(ObjectDBFactory):
    """A room of the game's own Room typeclass, for tests."""

    db_key = factory.Sequence(lambda n: f"Test Room {n}")
    db_typeclass_path = "typeclasses.rooms.Room"


class GMCharacterFactory(ObjectDBFactory):
    """
    Factory for creating GM Character objects for testing.
    """

    db_key = factory.Sequence(lambda n: f"GM_{n}")
    db_typeclass_path = "typeclasses.gm_characters.GMCharacter"


class StaffCharacterFactory(ObjectDBFactory):
    """
    Factory for creating Staff Character objects for testing.
    """

    db_key = factory.Sequence(lambda n: f"Staff_{n}")
    db_typeclass_path = "typeclasses.gm_characters.StaffCharacter"


class CompanionObjectFactory(ObjectDBFactory):
    """
    Factory for creating CompanionObject instances for testing.
    """

    db_key = factory.Sequence(lambda n: f"Companion_{n}")
    db_typeclass_path = "typeclasses.companions.CompanionObject"


class EmailAddressFactory(factory.django.DjangoModelFactory):
    """
    Factory for creating EmailAddress instances for testing.
    """

    class Meta:
        model = EmailAddress

    user = factory.SubFactory(AccountFactory)
    email = factory.LazyAttribute(lambda obj: obj.user.email)
    verified = False
    primary = True


class EmailConfirmationFactory(factory.django.DjangoModelFactory):
    """
    Factory for creating EmailConfirmation instances for testing.
    """

    class Meta:
        model = EmailConfirmation

    email_address = factory.SubFactory(EmailAddressFactory)
    sent = factory.LazyFunction(timezone.now)

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        """
        Use EmailConfirmation.create() to generate proper key.
        """
        email_address = kwargs.pop("email_address")
        sent = kwargs.pop("sent", timezone.now())

        confirmation = EmailConfirmation.create(email_address)
        confirmation.sent = sent
        confirmation.save()

        return confirmation


class MediaFactory(factory.django.DjangoModelFactory):
    """Factory for Media instances.

    Player uploads by default; pass player_data=None, slug=... for staff art.
    """

    class Meta:
        model = Media

    player_data = factory.SubFactory("world.roster.factories.PlayerDataFactory")
    slug = None
    cloudinary_public_id = factory.Sequence(lambda n: f"test_media_{n}")
    cloudinary_url = factory.LazyAttribute(
        lambda obj: f"https://res.cloudinary.com/test/image/upload/{obj.cloudinary_public_id}",
    )
    media_type = "photo"
    title = factory.Sequence(lambda n: f"Test Media {n}")
    file_size_bytes = None


class PageBackgroundFactory(factory.django.DjangoModelFactory):
    """Factory for PageBackground instances.

    Deliberately no ``django_get_or_create`` on ``slot`` — unlike RoomProfile,
    there's no auto-creation race to dedupe against, and the model test
    (``test_slot_is_unique``) exercises the real unique constraint by creating
    two rows for the same slot and expecting ``IntegrityError``.
    """

    class Meta:
        model = PageBackground

    slot = PageBackgroundSlot.HOMEPAGE
    art = None


class RoomProfileFactory(factory.django.DjangoModelFactory):
    """Factory for creating RoomProfile instances for testing.

    Note: Room.at_object_creation() auto-creates a RoomProfile, so this factory
    uses django_get_or_create to return the existing profile rather than
    attempting a duplicate insert.
    """

    class Meta:
        model = RoomProfile
        django_get_or_create = ("objectdb",)

    objectdb = factory.SubFactory(ObjectDBFactory, db_typeclass_path="typeclasses.rooms.Room")

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        """Apply non-lookup kwargs even when the row already exists.

        Room.at_object_creation() auto-creates a RoomProfile when an Evennia
        Room is saved. Without this override, factory_boy's default
        django_get_or_create returns the existing row and silently discards
        any kwargs the test passed beyond ``objectdb``.
        """
        lookup_field = "objectdb"
        objectdb = kwargs.pop(lookup_field)
        instance, _created = model_class.objects.get_or_create(
            **{lookup_field: objectdb},
            defaults=kwargs,
        )
        if not _created and kwargs:
            for field, value in kwargs.items():
                setattr(instance, field, value)
            instance.save()
        return instance


class RoomDescVariantFactory(factory.django.DjangoModelFactory):
    """Factory for a season/phase room description variant (#3291)."""

    class Meta:
        model = RoomDescVariant

    room_profile = factory.SubFactory(RoomProfileFactory)
    season = None
    phase = None
    description = factory.Sequence(lambda n: f"Variant description {n}.")
