# Django Development Guidelines

This document contains Django-specific development guidelines for Arx II. These rules should be followed when working with Django models, views, serializers, and other Django components.

## Model Field Choices

### Use Django TextChoices and IntegerChoices
**Always use Django's built-in choice classes instead of Enums with manual choice generation.**

```python
# CORRECT - Use Django TextChoices
class StoryStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    INACTIVE = "inactive", "Inactive"

# In models
status = models.CharField(choices=StoryStatus.choices, default=StoryStatus.INACTIVE)

# WRONG - Don't use Enums with manual choice generation
class StoryStatus(Enum):
    ACTIVE = "active"
```

**Benefits:**
- Cleaner, more readable code
- Better admin interface labels
- Native Django integration
- Better IDE support and type checking

In a constraint `condition=`/`check=`, compare a choices field to the member
(`Q(holder_type=HolderType.PERSONA)`), never a typed string: the stored value is
lower case, a wrong-case literal never matches a row, and the index then enforces
nothing (#4476). `world/tests/test_constraint_choice_literals.py` fails on any such literal.

## Migration Management for a New Subsystem

**#2906 collapsed every first-party app into one** (package `world`, label
`arxii`; see ADR-0195, `docs/evennia-quirks.md`). There is no longer a "new
app" case: a new subsystem is a new `world/<name>/` sub-package with its own
`models.py` (imported by `world/models.py`'s aggregator, guarded by
`world/tests/test_aggregators.py`), and its migration lands in the single
existing `src/world/migrations/` history via a normal
`arx manage makemigrations arxii` - the same command used for every other
model change, first-party-app-wide.

The clean-slate fake-to-zero / delete-migrations / regenerate-`0001_initial`
squash workflow this section used to prescribe (per app, before merging to
main) is now obsolete for this case: there is one `0001_initial.py`,
already flattened by the collapse, and re-squashing it defeats the point -
see ADR-0195's rejection of periodic squash/regeneration as a standing
strategy. **Do NOT drop or flush the database** and do not fake-zero
`arxii` - the dev database holds fixture data and test state that is
time-consuming to reconstruct.

**IMPORTANT: Do NOT drop or flush the database.** The dev database contains fixture data
and test state that is time-consuming to reconstruct; the production database holds the
only copy of our authored content (ADR-0237/ADR-0238) and is never dropped, full stop.
Use `--fake` and `--fake-initial` to reset migration state without destroying data. A
dev database whose schema is genuinely irrecoverable is rebuilt with `just pull-prod`
(read-only backup fetch, restores into dev), not by dropping and re-seeding.

## ViewSets and API Design

### Required Components for All ViewSets

**Every ViewSet must include:**

1. **Filters**: Use django-filter for flexible query capabilities
2. **Pagination**: Custom pagination classes for consistent API responses
3. **Permissions**: Proper permission classes for security
4. **Serializers**: Separate serializers for different operations when needed

### Permission Classes

**All ViewSets must have permission classes that:**

- **Create/Update/Delete**: Restricted to staff or entity 'owner'
- **Read Operations**:
  - Public entities: Open to authenticated users
  - Private/Hidden entities: Restricted to staff, owner, or explicitly allowed parties

```python
class StoryPermission(permissions.BasePermission):
    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return request.user.is_authenticated
        return request.user.is_staff or self.is_owner(request, view)

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return self.can_read_story(request.user, obj)
        return self.is_owner_or_staff(request.user, obj)
```

### Filters

**Use django-filter for all ViewSets:**

```python
class StoryFilter(django_filters.FilterSet):
    status = django_filters.ChoiceFilter(choices=StoryStatus.choices)
    privacy = django_filters.ChoiceFilter(choices=StoryPrivacy.choices)
    owner = django_filters.ModelChoiceFilter(queryset=Account.objects.all())

    class Meta:
        model = Story
        fields = ['status', 'privacy', 'owner', 'is_personal_story']
```

### Pagination

**List endpoints are paginated by default (ADR-0138).**
`REST_FRAMEWORK["DEFAULT_PAGINATION_CLASS"]` is `web.api.pagination.DefaultPagination`
(PageNumber, `page_size=50`), so a new ViewSet is paginated **without doing
anything** — you can no longer leak an unbounded list by forgetting
`pagination_class`. Opt out **explicitly** only when the result set is
intrinsically small (a lookup table, a per-scene queue, one character's
sanctums):

```python
class SpeakerQueueViewSet(viewsets.ReadOnlyModelViewSet):
    pagination_class = None  # intrinsically small — bare array is fine
```

**Custom pagination classes** (a different `page_size`, extra metadata) still
apply per-ViewSet:

```python
class StandardResultsSetPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100
```

### ViewSet Example

```python
class StoryViewSet(viewsets.ModelViewSet):
    queryset = Story.objects.all()
    serializer_class = StorySerializer
    permission_classes = [StoryPermission]
    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_class = StoryFilter
    pagination_class = StandardResultsSetPagination
    search_fields = ['title', 'description']
    ordering_fields = ['created_at', 'updated_at', 'title']
    ordering = ['-updated_at']
```

### ViewSet Anti-Patterns to Avoid

**Never use custom `get()` methods when filters or queryset can handle the logic:**

```python
# WRONG - Custom get method with manual query param handling
class SpeciesListView(APIView):
    def get(self, request):
        heritage_id = request.query_params.get("heritage_id")
        queryset = Species.objects.filter(allowed_in_chargen=True)
        if heritage_id:
            pass  # full list
        else:
            queryset = queryset.filter(name__iexact="Human")
        serializer = SpeciesSerializer(queryset, many=True)
        return Response(serializer.data)

# CORRECT - Use ViewSet with FilterSet
class SpeciesViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Species.objects.filter(allowed_in_chargen=True)
    serializer_class = SpeciesSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = SpeciesFilter
```

**Never convert model instances to dicts before passing to serializers:**

```python
# WRONG - Manual dict conversion defeats the purpose of serializers
species_data = [
    {"id": s.id, "name": s.name, "description": s.description} for s in queryset
]
serializer = SpeciesSerializer(species_data, many=True)

# CORRECT - Pass queryset/instances directly to serializer
serializer = SpeciesSerializer(queryset, many=True)
```

**Use `@action` decorators for custom endpoints on ViewSets:**

```python
# WRONG - Separate APIView for related action
class SubmitDraftView(APIView):
    def post(self, request):
        draft = CharacterDraft.objects.filter(account=request.user).first()
        # ... process draft

# CORRECT - Action on the ViewSet
class CharacterDraftViewSet(viewsets.ModelViewSet):
    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        draft = self.get_object()
        # ... process draft
```

## Testing Guidelines

### Test Coverage Philosophy

**Three layers, not coverage** (#3657, ADR-3657, `docs/testing/README.md`): a
journey per thing a player does, driven on the real seam through
`integration_tests.harness.JourneyCase` and asserting what the player was told;
fuzz at those seams with Hypothesis; cross-system integration where one app's
change breaks another. A unit test is written only as the evidence of a bug fix
(failing before the fix, passing after), marked `@tag("regression")` with a
docstring beginning `Regression for #<issue>.`. A rule a journey cannot reach
gets a Hypothesis property in `integration_tests/fuzz/`, stated from a spec, a
docstring or a ruling (ADR-4248).

- ✅ **Test**: the story a player lives through, on the seam they reach it by
- ❌ **Don't Test**: Django's built-in functionality (save(), delete(), field
  options, admin registration), the shape of a dict or queryset, that a mock
  was called, `__str__`, that a factory builds

### Use FactoryBoy for All Test Data

**Always use FactoryBoy factories instead of creating models directly:**

```python
# CORRECT - Use FactoryBoy
class StoryFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Story

    title = factory.Faker('sentence', nb_words=4)
    description = factory.Faker('paragraph')
    status = StoryStatus.ACTIVE
    privacy = StoryPrivacy.PUBLIC

# In tests
story = StoryFactory()
stories = StoryFactory.create_batch(5)

# WRONG - Don't create models directly
story = Story.objects.create(title="Test Story", description="Test")
```

### Performance Optimization

**Use `setUpTestData` for reusable test data:**

```python
class StoryViewSetTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        """Create data once for the entire test class"""
        cls.user = AccountFactory()
        cls.staff_user = AccountFactory(is_staff=True)
        cls.story = StoryFactory()
        cls.private_story = StoryFactory(privacy=StoryPrivacy.PRIVATE)

    def test_story_list_authenticated(self):
        """Test that authenticated users can list public stories"""
        self.client.force_authenticate(user=self.user)
        response = self.client.get('/api/stories/')
        self.assertEqual(response.status_code, 200)
```

**Benefits of `setUpTestData`:**
- Data created once per test class, not per test method
- Significant performance improvement for test suites
- Wrapped in database transactions for isolation

### Test Structure

**Organize tests by the story they protect, not by layer.** One class per
journey, named for what the player is doing; the per-layer shape (a model
class, a serializer class, a viewset class, a permission class per model) is
the accreted shape the #3657 audit is removing, and new tests must not add to
it.

```python
from integration_tests.harness import JourneyCase


class APlayerOffersTheirStoryToAGM(JourneyCase):
    """The offer reaches the GM's inbox and the GM can accept it."""

    def test_the_gm_is_told_and_the_story_moves(self) -> None: ...
    def test_an_offer_to_a_non_gm_is_refused_with_a_reason(self) -> None: ...


@tag("regression")
class OfferParsingKeepsTheTrailingNote(TestCase):
    """Regression for #<issue>. An offer whose text ends in a note is not cut short."""
```

A journey lives in `src/integration_tests/` (PostgreSQL-only); a marked
regression test stays in the app's `tests/`, and the parser's branches get a
property in `integration_tests/fuzz/`. The PR's Verification names the journey row in
`docs/testing/journeys.md` that covers the change.

### Test Naming Convention

**Use descriptive test method names:**

```python
def test_authenticated_user_can_list_public_stories(self):
def test_staff_user_can_create_story(self):
def test_story_owner_can_update_story(self):
def test_private_story_not_visible_to_non_owners(self):
```

## API Response Standards

### Consistent Error Responses

**Use DRF's standard error format:**

```python
{
    "detail": "Error message",
    "field_errors": {
        "field_name": ["Specific field error"]
    }
}
```

### Pagination Response Format

**Consistent pagination wrapper:**

```python
{
    "count": 123,
    "next": "http://api.example.org/accounts/?page=4",
    "previous": "http://api.example.org/accounts/?page=2",
    "results": [...]
}
```

### Serializer Guidelines

**Use separate serializers for different operations:**

```python
class StoryListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for list views"""

class StoryDetailSerializer(serializers.ModelSerializer):
    """Full serializer for detail views"""

class StoryCreateSerializer(serializers.ModelSerializer):
    """Serializer for create operations with validation"""
```

## Security Best Practices

### Permission Checking

**Always implement proper permission checking:**

1. **Authentication**: All API endpoints require authentication unless explicitly public
2. **Authorization**: Check user permissions for each operation
3. **Object-Level Permissions**: Use `has_object_permission` for instance-level checks
4. **Field-Level Security**: Hide sensitive fields from unauthorized users

### Input Validation

**Validate all input at the serializer level:**

```python
class StorySerializer(serializers.ModelSerializer):
    def validate_title(self, value):
        if len(value.strip()) < 3:
            raise serializers.ValidationError("Title must be at least 3 characters")
        return value.strip()

    def validate(self, data):
        # Cross-field validation
        if data.get('privacy') == StoryPrivacy.PRIVATE and not data.get('owners'):
            raise serializers.ValidationError("Private stories must have owners")
        return data
```

## Import Guidelines

### Use Global Imports by Default

**Always use global imports at the top of the file unless there's a specific reason not to:**

```python
# CORRECT - Use global imports
from django.contrib.auth import get_user_model
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from world.stories.models import Story

class MyView(APIView):
    def get(self, request):
        user = get_user_model().objects.get(id=1)
        return Response({'user': user.username})
```

### When to Use Local Imports

**Only use local imports in these specific situations:**

1. **Circular Import Prevention**: When two modules would import each other
2. **Avoid Premature Model Loading**: When importing before Django has fully loaded
3. **Dynamic/Conditional Imports**: When the import depends on runtime conditions

```python
# CORRECT - Local import to avoid circular dependency
def my_function():
    from world.stories.models import Story  # Avoids circular import
    return Story.objects.all()

# WRONG - Unnecessary local import
def my_function():
    from django.contrib.auth import get_user_model  # No reason for local import
    return get_user_model().objects.all()
```

### Evennia Model Imports

**Evennia models are nearly always safe to import globally:**

```python
# CORRECT - Evennia models are safe to import
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.scripts.models import ScriptDB

# Evennia models will never import from our apps, so no circular import risk
```

**Exception**: Only use local imports for Evennia models if you're in a module that runs during Django startup before Evennia is fully loaded.

### Django-Filter Best Practices

**Follow the established pattern used in existing apps like `world.roster.filters`:**

```python
# CORRECT - Simple filters using field names and method-based custom filtering
import django_filters
from world.stories.models import Story

class StoryFilter(django_filters.FilterSet):
    status = django_filters.ChoiceFilter(choices=StoryStatus.choices)
    owner = django_filters.CharFilter(method='filter_owner', label="Owner Username")
    search = django_filters.CharFilter(method='filter_search', label="Search")

    class Meta:
        model = Story
        fields = ['status', 'privacy', 'is_personal_story']

    def filter_owner(self, queryset, name, value):
        """Filter by owner username"""
        return queryset.filter(owners__username__icontains=value)

    def filter_search(self, queryset, name, value):
        """Search in title and description"""
        return queryset.filter(
            models.Q(title__icontains=value) |
            models.Q(description__icontains=value)
        )

# AVOID - Complex ModelChoiceFilter setups that can cause version compatibility issues
class StoryFilter(django_filters.FilterSet):
    owner = django_filters.ModelChoiceFilter(queryset=AccountDB.objects.all())  # Can cause issues
```

**Key Principles:**
- Use simple field filters (`NumberFilter`, `CharFilter`, `ChoiceFilter`) where possible
- Use method-based custom filtering for complex queries
- Avoid `ModelChoiceFilter` unless absolutely necessary - use `CharFilter` with methods instead
- Focus on functionality over perfect form field types - usability matters more
- Test filters through API endpoint tests, not isolated filter tests

## Code Quality Standards

These standards apply across all Django (and broader Python) work in this repo.

- **Type Annotations Required in Typed Apps**: All functions in apps listed under `[tool.ty.src].include` in `pyproject.toml` **must** have type annotations for all arguments and return types. A pre-commit hook (`check-type-annotations`) enforces this via ruff ANN rules on staged files. If a function truly cannot be annotated, add an inline `# noqa: ANN` with a comment explaining why. The typed apps list is maintained in both `pyproject.toml` and `tools/check_type_annotations.py` — keep them in sync when adding new apps
- **ty Type Checking**: Strategic type checking via `ty` covers complex business logic apps (see `[tool.ty.src].include`). Skip Django CRUD boilerplate
- **No Relative Imports**: Always use absolute imports (e.g., `from world.roster.models import Roster` not `from .models import Roster`) - relative imports are a flake8 violation for this project
- **Environment Variables**: Use `.env` file for all configurable settings, provide sensible defaults in settings.py
- **No Django Signals**: Never use Django signals (post_save, pre_save, etc.) - they create difficult-to-trace bugs. Always use explicit service function calls that can be tested and debugged easily
- **Migrations**: When model changes require migrations, use `arx manage makemigrations <app>` to generate them. Always use the `arx manage` commands for migrations to ensure correct Django settings are loaded. After generating, apply with `arx manage migrate`
- **Data migrations are REQUIRED where authored content is at risk** (ADR-0237, superseding ADR-0013): as of alpha the production database holds authored content — codex entries, lore prose, techniques, traditions, conditions, check types, catalogs, grid rooms — that exists nowhere else. Any `RemoveField`/`DeleteModel` on an authored-content table **must** declare its data disposition in the PR: *restructure* (a `RunPython` in the same migration carries the data across — mandatory), *deliberate discard* (stated, signed off, recoverable only from backup), or *empty in production* (a claim checked against prod, never assumed from a dev database). `RenameField` is not data loss — the data survives — though it stays flagged on the separate rollback-compatibility axis (`docs/operations/observability-baseline.md` §4.5). Deploy applies `migrate --noinput` unattended on every converge, so the merged migration is itself the destructive act; PR review is the only gate. Play-state tables (characters, sheets, XP, scenes, encounters) are alpha-resettable and still need no backfill.
- **Line Length**: Respect 100-character line limit even with indentation - break long lines appropriately
- **Model Instance Preference**: Always work with model instances rather than dictionary representations. Only serialize models to dictionaries when absolutely necessary (API responses, Celery tasks, etc.) using Django REST Framework serializers. This preserves access to model methods, relationships, and SharedMemoryModel caching benefits
- **Avoid Dict Returns**: Never return untyped dictionaries from functions. Use dataclasses, named tuples, or proper model instances for structured data. Dictionaries should only be used for wire serialization or when truly dynamic key-value storage is needed. Always prefer explicit typing over generic Dict[str, Any]
- **Separate Types Files**: Place dataclasses, TypedDicts, and other type declarations in dedicated `types.py` files within each app/module. This prevents circular import issues when the types need to be referenced across multiple modules. Import types using `from app.types import TypeName`
- **Don't add `Meta.ordering` to models unless necessary**: Default model ordering is not free — it adds an `ORDER BY` to every query against that model, including ones that don't need it. Only set `Meta.ordering` for sequential data with a meaningful natural order, like Chapters or Episodes. ViewSets that paginate querysets **must** add `.order_by(...)` to their queryset (otherwise pagination is unstable across requests and DRF emits `UnorderedObjectListWarning`) — that is the right place to put ordering, not on the model.
- **Prefer Inheritance Over Protocols**: Use concrete base classes with abstract methods instead of Protocol classes for type safety. All objects in our codebase inherit from shared base classes (BaseState, BaseHandler, etc.). When mypy compliance requires type annotations, prefer adding abstract methods to base classes rather than creating Protocol classes. This maintains clear inheritance hierarchies and ensures methods are actually implemented. Use Protocol only for true duck typing scenarios with external libraries.
- **Service Functions Use Model Instances**: Service functions should never accept slug strings for lookups. Always pass model instances or primary keys. Slugs are only for user-facing search APIs where users search by text and receive objects with IDs for subsequent operations. This applies to all internal service layer code.
- **Avoid Denormalization**: Don't copy data from related models into a local field to save joins. If a value is derivable via a relationship (e.g., a scene's story is derivable from scene → episode → story), don't store it redundantly. Denormalized copies create data integrity risks — if the source changes, the copy is stale, and adding verification infrastructure to keep them in sync negates any join savings. Only denormalize when the value is genuinely different per-instance (e.g., a per-encounter risk level) rather than a cached copy of a related field.
- **Avoid Denormalized Foreign Keys**: When a model has a FK to a parent and optionally a FK to a child of that parent (e.g., `condition` + `stage` where stage implies condition), either make one FK derivable from the other or add `clean()` validation to ensure consistency. Don't create situations where FKs can contradict each other. If the child FK is nullable (null = applies to all), keep the parent FK for direct queries but validate the relationship.
- **TextChoices in constants.py**: Place Django TextChoices/IntegerChoices in a separate `constants.py` file rather than as nested classes inside models. This avoids circular import issues when serializers or other modules need to reference the choices, and makes it clearer these are shared constants.
- **No Queries in Loops**: Never execute database queries inside loops, serializer methods that recurse, or while loops that traverse relationships. Use annotations, prefetch_related with bounded depth, or restructure to batch queries. Recursive serializers are acceptable only when paired with bounded prefetch_related in the view (e.g., `prefetch_related("children__children__children")` limits depth to 4 levels).
- **No page or search gets slower as more characters are made** (#5802): two rules hold it. Each query finds its rows through an index, and the number of queries does not grow with the number of rows it passes over (a thousand indexed lookups are still a thousand lookups: ask for the rows this person may see, never load all and drop most). Foreign keys are indexed for you. A name is not: PostgreSQL compiles `__iexact` and `__icontains` to `UPPER(col)`, which a plain index on the column cannot answer. On a table that grows with players, a new lookup of that kind gets its index in `world/scenes/sql/lookup_indexes_forward.sql` (through a new migration once that file has shipped) and a line in `core_management/tests/test_lookup_indexes.py`. Short lists that staff write need neither.
- **No Management Commands**: Do not create Django management commands unless explicitly requested. Use existing tools: fixtures for seed data, the Django admin for data management, service functions for business logic, and the `arx` CLI for development tasks.
- **No Backwards Compatibility in Dev**: Never add legacy format support, backwards-compatibility shims, or dual-format handling. Accept only the current format. This avoids unnecessary code complexity and maintenance burden. **Scope: code, wire formats and APIs — never persisted data.** Deleting an authored-content column instead of migrating it is not "no backwards compat," it is data loss (ADR-0237).
- **Preserve Every Database**: Production holds the only copy of our authored content (ADR-0237/ADR-0238) and is never a candidate for destruction under any circumstances; the sanctioned destructive tools (`infra/scripts/restore.sh`, `just pull-prod`) each demand an explicit overwrite flag and a human. The dev database contains fixture data and test state that is time-consuming to reconstruct. Do NOT drop, flush, or destroy either database. For migration work: use `arx manage migrate app_name zero` to fake-migrate down, then regenerate — this preserves the database while resetting an app's migration state. Never delete the database as a shortcut to fix migration issues.
- **PostgreSQL Only (production)**: This project uses PostgreSQL exclusively in production. Freely use PG-specific features: recursive CTEs, materialized views, JSONB operators, window functions, `DISTINCT ON`, etc. Don't write database-agnostic workarounds in production code; use the Postgres feature directly.

  **For tests, see the two-tier model in the `running-tests` skill.** The SQLite inner-loop tier is a developer convenience that exposes PG-specific features as `@tag("postgres")` skips; the Postgres parity tier (every CI run, `just test-parity` locally) always runs the full chain. New tests should pass on both tiers unless they exercise PG-specific code, in which case `@tag("postgres")` is the correct decoration.
- **`# noqa` Suppression Policy**: `# noqa` comments for our custom linters should be rare exceptions, not a convenient escape hatch. Only suppress when fixing the violation would cause more harm than good — for example, necessitating a massive and inelegant refactor. Every suppression MUST include a brief justification comment explaining why (e.g., `# noqa: SHARED_MEMORY — abstract mixin used by multiple apps`). Custom linter tokens: `PREFETCH_STRING`, `STRING_LITERAL`, `SHARED_MEMORY`, `USE_FILTERSET`, `GETATTR_LITERAL`, `CACHED_PROPERTY_IMPORT`, `OBJECTDB_PARAM`, `IDMAPPER_MUTATE_ORDER`, `IDMAPPER_ONLY`, `VIEW_MEMO`. `VIEW_MEMO` (`view-memo` hook): per-request state kept on a view/serializer — either a None-defaulted private class attribute or the lazy `hasattr(self, "_x")` / `self._x = ...` form inside a method; only constant configuration earns a suppression, a memo never does (ADR-0260, #3597, #3622)

  **Suppression counts are ratcheted** (`tools/lint_noqa_ratchet.py` + `tools/noqa_ratchet_baseline.txt`, enforced by the `noqa-ratchet` pre-commit hook): the per-token count of `# noqa` suppressions under `src/` may only go down. Adding a new suppression fails the hook until the baseline is deliberately bumped in the same commit with a justification — build the missing scaffolding instead of silencing the linter. When an audit tranche retires suppressions, lower the baseline in the same PR to lock the progress in. (Currently ratcheted: `GETATTR_LITERAL`; `IDMAPPER_ONLY` is pinned at zero.)
- **SharedMemoryModel Default**: All concrete Django models should use `SharedMemoryModel`. Both lookup tables and per-instance data benefit from the identity-map cache. Only suppress with `# noqa: SHARED_MEMORY` and a justification
- **Never bulk-`.update()`/`.bulk_update()` a `SharedMemoryModel`**: Evennia's idmapper intercepts model construction (`SharedMemoryModelBase.__call__`) and returns the cached in-memory instance for a pk instead of the freshly-queried row whenever one is already resident — but bulk `.update()`/`.bulk_update()` write directly to the DB via raw SQL and never go through `.save()`, so they never invalidate that cache. A cached instance elsewhere in the process (or in the same test, via a factory-held reference) keeps reading the stale value even after the bulk write lands in Postgres. When you need to flip a field on N rows, loop and call `.save(update_fields=[...])` on each fetched/cached instance instead — it costs N writes instead of 1, but it's the only path that actually updates what the rest of the process sees. (Found the hard way in #1899: a bulk `MissionInstance.objects.filter(pk__in=ids).update(is_paused=True)` silently left already-cached instances reporting `is_paused=False`.)
- **Never `.only()`/`.defer()` a `SharedMemoryModel`** (ADR-0261): the same interception is why a narrowed load is unsafe. A row whose *first* load in a process goes through `.only(...)` is resident with the other columns missing, and every later full-column query hands back that same narrowed instance without copying the columns onto it. The next read of a missing field goes through Django's deferred-attribute getter, whose `refresh_from_db(fields=[...])` also gets the resident instance back, skips the still-deferred field and raises `KeyError`. That was Sentry ARX2-9 (2026-09-03): the CG beginnings list prefetched codex grants with `.only("beginnings_id", "entry_id")` and the Beginnings admin change page 500'd on `is_perspective` until restart. Nothing is saved by narrowing a row the identity map loads once. Drop the `.only`/`.defer`; if a projection is truly wanted (pk walks, counts), use `.values()`/`.values_list()`, which never instantiate a model. Enforced by `tools/lint_only_defer.py` (`lint-only-defer` hook, `# noqa: IDMAPPER_ONLY` with a reason, ratcheted at zero).
- **Prefetching a list**: for a list that is simply a parent's rows, use a plain `prefetch_related("rows")` with `# noqa: PREFETCH_STRING`, and read `parent.rows.all()`. The base model drops that list on every write to a row in it (ADR-5771). Do not narrow its queryset, because the narrowed list stays on the shared parent for every later reader. For a list that the code filters or works out itself, use `Prefetch(to_attr=...)` onto a `PrunedCachedProperty` (ADR-0298), never onto a bare attribute. The `sharedmemory-model` skill has the details
- **cached_property must come from Django**: Use `from django.utils.functional import cached_property` exclusively. `functools.cached_property` silently breaks `Prefetch(to_attr=...)` because Django's prefetch machinery checks `isinstance` against its own class. Enforced by `lint_cached_property_import.py`. See `src/evennia_extensions/CACHED_PROPERTY_STANDARD.md` for full rationale.
- **A walk across another package's tables belongs to that package**: some lookups cross two or more relations into tables another package owns (`character_sheet__roster_entry__tenures__player_data__account`). Write such a walk once, as a queryset method, a manager method or a filter function of the package that owns those tables. Every other package calls it. Writing the walk by hand at a call site is the mistake, even when it is short, because the next change to those tables has to find every copy. `world.roster.selectors.played_by` is the worked example (#5585): before it, 23 files spelled the walk from a character to its player. When the method you need does not exist, add it to the owning package in the same PR.
- **Do the shared step inside the function, not at every call site**: sometimes most callers of a function prepare the same thing first. They convert a unit, fetch a row to pass in, or build the same small object. Change the function to take what the callers already hold and do that step itself. `perform_check(difficulty_level=...)` is the worked example (#5583). A package as a whole works the same way: call its service functions, and add or widen one when it does not offer what you need. Do not import its private helpers or reach into its models.
- **Constants over String Literals**: Never return spaceless string literals or compare against them. Use `TextChoices`, `IntegerChoices`, or module-level constants. This prevents typo bugs and makes refactoring safe
- **FilterSets in Views**: Always use `django-filter` FilterSet classes for query parameter handling in ViewSets and Views. Never access `request.query_params` or `request.GET` directly

## Idmapper Rollback Staleness (mutate-then-validate order)

Ruled 2026-08-27 (Apostate, ruling 7): a convention + a narrow lint, deliberately
**no rollback hook**.

**The rule: inside an atomic block, complete ALL validation/raises BEFORE the
first in-place mutation of a `SharedMemoryModel` instance. Never mutate-then-validate.**

**The failure mechanism.** Evennia's idmapper returns the same cached in-memory
instance for a given pk from every `.get()`/`.filter()` call that hits it — that is
the entire point of the identity map (see ADR-0008). If code inside
`transaction.atomic()` mutates a cached instance's attribute in place (`obj.balance -=
amount`, `obj.save()`) and *then* raises — closing the block and rolling back the
DB write — the row in Postgres reverts, but the mutated Python object sitting in the
identity map does not: nothing about a rollback touches process memory. Evennia also
disables the `request_finished` signal that would otherwise flush the cache between
requests. So the phantom value survives for the rest of the process lifetime, and the
next `.get()` for that pk — in this request, the next request, or a test — hands back
the same poisoned instance. A later read reports a value the database never actually
held; a later compound write can bake the phantom back into a fresh save.

**Why a lint instead of a rollback hook:** hooking `transaction.on_commit`'s rollback
counterpart to flush touched instances would have to track every mutated instance per
atomic block process-wide — expensive, easy to get wrong, and it treats the symptom.
The actual bug is always a specific code shape: validation that could have run first
ran after a mutation instead. Ordering it correctly costs nothing and eliminates the
hazard at the source.

**A refused ModelForm is the sanctioned exception to "never flush":** validating a bound
ModelForm or formset writes the posted values onto the cached instance, so after rendering
the errors, per-row `flush_from_cache(force=True)` of each instance the refused form
mutated is correct (it is not the "flush after save" anti-pattern); use
`web.admin.authoring.identity_map.flush_refused_instances`, in a `try/finally` around the render.
A view that assigns posted values onto a saved row by hand (`setattr` then `full_clean()`, no
form) has the same hazard on every exit after the first assignment, an early refusal included;
pass the row itself to the same helper (the Authoring Workbench row editor, #4543).
The stock Django admin needs none of this by hand: `ArxAdminSite.register` gives every admin
over shared rows `RefusedSaveRestoreMixin`, which puts the bound rows back in place on a
refusal or a failed save (#4626, ADR-4626).
`refresh_from_db()` does not undo it: its query goes through the identity map, gets the same
polluted instance back and copies the refused values onto themselves.

**A spend that a later step can still refuse** is the game-side form of the same hazard: when
the refusal cannot move ahead of the write (a ritual's service refuses after its components are
consumed), keep the rows in a `core.identity_map.CacheGuard` before the write and restore them
from a context manager entered OUTSIDE the `transaction.atomic()`, so it runs after the
rollback (`PerformRitualAction._spend_restored_on_raise`,
`world.items.services.materials.consumption_restored_on_raise`,
`world.magic.services.conversion.conversion_restored_on_raise`; #4735).

**Test-side convention:** a test that intentionally triggers a rollback inside an
atomic service call and then re-reads the row **must** call
`Model.flush_instance_cache()` before the read, or the assertion silently checks the
identity-map's stale copy instead of the database. See the existing precedents:
`world/progression/tests/test_kudos.py:519` and `world/currency/tests/test_currency.py:327`.

**Lint:** `tools/lint_idmapper_mutation_order.py` (`lint-idmapper-mutation-order` pre-commit
hook, scoped to `src/world/`) flags the narrow shape that actually bit us: a `raise`
appearing after a same-block sequence that both mutates an attribute on some name and
calls `.save(...)` on that same name, inside `transaction.atomic()`. It does not try to
catch the general case — too noisy — only mutate-save-then-raise. Suppress a
deliberate keeper with `# noqa: IDMAPPER_MUTATE_ORDER` and a stated reason (added to
the custom linter token list above).

**Between tests the identity map is emptied, forced.** The test runner's per-test
hook (`core.testing.flush_test_caches`, installed by `TimedEvenniaTestRunner`)
calls `flush_instance_cache(force=True)` on every `SharedMemoryModel` after every
test (#3657 tranche 1). Evennia's own flush keeps any object carrying an
NAttribute, and the command handler sets `ndb.last_cmd` on whoever typed a line,
so a character that ran one command in test_A used to survive into test_B with no
row behind it; `SharedMemoryManager.get` answers a pk lookup from the cache without
a query, so test_B's `create_object` with no home resolved `DEFAULT_HOME` (`#2`) to
it and wrote a home the database did not hold (PR #4360, ten magic tests, two CI
runs, a different worker each time). A test that goes red under the forced flush
was relying on two lookups being one cached instance across tests; fix the test,
never the flush.

## FactoryBoy `django_get_or_create` Gotcha

This expands the FactoryBoy guidance in "Use FactoryBoy for All Test Data" above with a sharp edge worth calling out explicitly.

**FactoryBoy gotcha: `django_get_or_create` silently drops non-lookup
kwargs.** When a `DjangoModelFactory` declares
`Meta.django_get_or_create = ("lookup_field",)` AND the row already
exists at create time, factory_boy returns the existing row and
**never applies any non-lookup kwargs you passed**. Example: if
something upstream (Evennia signal, `at_object_creation` hook,
fixture) already created the row, `FooFactory(name="X", color="red")`
returns the existing row with the existing color, not `red`. The bug
is invisible unless a test asserts on the dropped field.

When the underlying row may pre-exist via signals/hooks, override
`_create` to apply non-lookup kwargs after the lookup:

```python
@classmethod
def _create(cls, model_class, *args, **kwargs):
    lookup_field = "objectdb"  # or whichever lookup field the factory uses
    lookup_value = kwargs.pop(lookup_field)
    instance, created = model_class.objects.get_or_create(
        **{lookup_field: lookup_value}, defaults=kwargs,
    )
    if not created and kwargs:
        for field, value in kwargs.items():
            setattr(instance, field, value)
        instance.save()
    return instance
```

## ViewSet & API Design (Standards)

These standards complement the "ViewSets and API Design" section above, which covers the required components (filters, pagination, permissions, serializers) and concrete patterns. The bullets below capture the higher-level design rules.

- **Separate ViewSet for related model CRUD**: Custom actions on a ViewSet should operate on that ViewSet's own model (e.g., lifecycle transitions). If an action does create/read/update/delete on a *different* model, extract it into its own ViewSet with proper serializers and filters. Example: invitation CRUD belongs in an `EventInvitationViewSet`, not as custom actions on `EventViewSet`
- **No implicit first-item selection**: Never silently select the first item from a queryset or list when the choice should be user-specified. If there are multiple valid options (e.g., which persona to act as), require explicit selection via request data. Picking `items[0]` hides a decision that should be the caller's
- **Prefer Django/DRF helpers over manual boilerplate**: Use `get_object_or_404` over manual `try/except DoesNotExist`. Use FilterSets over `request.query_params` access. Use DRF's destroy/create mixins over manual `.delete()` and `.create()` with hand-rolled error handling
- **Never use `str(exc)` in API responses**: Always use typed exception classes with a `user_message` property and an allowlist of safe messages (see `EventError`, `JournalError`, `ProgressionError` for the pattern). Raw `str(exc)` risks exposing internal details and triggers CodeQL warnings. Service functions should raise these typed exceptions, and views should use `exc.user_message`
- **Validation belongs in serializers, not views or services**: Views should be thin — accept request, delegate to serializer, return response. Do NOT wrap service calls in `try/except ValidationError` inside views; that indicates validation that belongs in a serializer's `validate()` / `validate_<field>()` methods, which DRF surfaces as 400 responses natively. If a view has `try/except DjangoValidationError as exc: raise serializers.ValidationError(...)`, that's a code smell — move the check into the serializer. Services do not duplicate serializer validation. There is exactly one path to an operation: serializer validates, serializer calls service, service performs the atomic work. Services may raise `ValidationError` only for defensive assertions against programmer errors (e.g., passing the wrong type) — not for user-input validation that belongs in a serializer.
- **Permissions belong in permission classes, not inline checks**: Inline `try/except GMProfile.DoesNotExist → raise PermissionDenied` (or similar) inside a view method is a code smell. Extract to a `BasePermission` subclass (e.g., `IsGM`, `IsGMOrStaff`). That way DRF's permission pipeline handles the 403 uniformly, auth logging/metrics work, and views can safely access `request.user.gm_profile` (or similar) without defensive checks.

## Generated API Schema (drf-spectacular)

Two committed files are generated from the DRF backend by `just gen-api-types`: `src/schema.json` and `frontend/src/generated/api.d.ts`. Backend Python is the single source of truth; the `.d.ts` is downstream output — never hand-edit it. CI's `api-types-drift` job regenerates the schema from the PR merged with main and fails if either committed file differs.

**What drifts the schema (all require a regen + commit of both files):**
- Any field/type change on a serializer or viewset.
- **Docstring-only edits** — drf-spectacular derives operation/field descriptions from Python docstrings on viewset `@action` methods and `SerializerMethodField` getters, so even a docstring-only edit changes the schema with no type change.
- **Adding a value to a `TextChoices`/`IntegerChoices` enum** that any serializer field exposes — drf-spectacular bakes the enum's choices and per-value help text into the schema's `<Enum>Enum` component. Easy to miss because adding an enum value feels like a constants-only edit.

**The one case where "the merge queue handles it" does NOT apply:** the merge queue (see CLAUDE.md #991) re-tests the PR against latest main at merge time, which covers runtime re-integration and migration ordering — but it does **not** regenerate committed generated files. If main changed any serializer while your PR was open, your committed `schema.json`/`api.d.ts` are now stale relative to main-merged code, and `api-types-drift` fails even though your branch didn't touch serializers. Fix: `git merge origin/main` → `just gen-api-types` (always regenerate — a git auto-merge of `schema.json` is often itself wrong, don't trust it) → commit → push → enqueue promptly (if main moves again before approval it can re-drift).

**A `TYPE_CHECKING`-only annotation on a `SerializerMethodField` getter breaks schema generation, not tests.** drf-spectacular calls `get_type_hints()` on getter methods, which evaluates annotations at runtime even under `from __future__ import annotations`. If the annotation references a name imported only under `if TYPE_CHECKING:`, schema generation raises `NameError`. Symptom: `just gen-api-types` / `arx manage spectacular` exits 1, but unit tests + `ty` + `pnpm typecheck` all pass (none of them run spectacular) — this only surfaces via CI's `api-types-drift`. Fix: import the type at runtime instead (safe as long as the imported module's own imports are `TYPE_CHECKING`-guarded, avoiding a circular import). When adding a new `SerializerMethodField`, run `just gen-api-types` as part of its verification, not just app tests.

## Admin Widgets for Large Tables

A `ForeignKey` to `RoomProfile` on any first-party `ModelAdmin` (or inline) goes in
`autocomplete_fields`, never a plain select and not `raw_id_fields`: rooms are searched
as you type, never scrolled (reviewer, 2026-09-09; tens of thousands of rooms are
coming). `RoomProfileAdmin.search_fields` backs the widget, so Django's admin check
(E039/E040) passes. Apply the same to any relation whose table will grow past a few
hundred rows (`RoomProfile`, `CharacterSheet`, `Persona`, `ItemInstance`); a small
vocabulary table (a `TextChoices` stand-in, a catalog of dozens) may keep the select.
Evennia's own admins are never edited (see CLAUDE.md, "Never edit dependency code").

## Admin Inlines With a One-Row-Per-Value Rule

An inline whose model is unique over the parent key plus another field (a tradition's
gift grants, a chart's levels, an organization's ranks) sets
`formset = OneRowPerFormSet` from `world.admin_utils`, or a subclass of it. Django's own
refusal for a doubled row is "Please correct the duplicate data for gift." - it names
neither the gift nor the two rows, and a staff member authoring a tradition put the same
gift on two rows (one per starting technique) and could not tell what was wrong (#4380).
The shared formset reads the model's own constraints and answers "Gift 'Shadowcraft' is
already on another row." on the doubled row and at the top of the inline; set
`duplicate_hint` on a subclass to add what to do instead. A custom formset on such an
inline subclasses `OneRowPerFormSet` rather than `BaseInlineFormSet` and keeps its own
`clean()`. `web/admin/tests/test_inline_duplicate_rows.py` walks the admin registry and
fails for any first-party inline with such a rule still on the stock formset; Evennia's
own inlines stay as shipped. When a row is meant to hold several picks (techniques,
members), give the inline a picker that can take more than one without ctrl-click
(`filter_horizontal` on a `StackedInline`), or the natural reading becomes one row per
pick.

These guidelines ensure consistent, secure, and maintainable Django applications within the Arx II codebase.
