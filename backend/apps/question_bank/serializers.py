from rest_framework import serializers
from apps.labs import command_practice
from .models import Technology, Scenario, Tag, Bookmark
from . import catalog_rules
from .scenario_copy import public_objectives


class TagSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["id", "name", "slug"]


class TechnologySerializer(serializers.ModelSerializer):
    scenario_count = serializers.IntegerField(read_only=True, required=False)
    practice_count = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = Technology
        fields = [
            "id", "name", "slug", "icon", "color", "description",
            "price", "is_free", "is_active", "coming_soon", "order", "scenario_count", "practice_count",
            "learning_path", "created_at",
            "maintenance_enabled", "maintenance_message",
            "maintenance_scheduled_start", "maintenance_scheduled_end",
        ]


class ScenarioListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for listing scenarios.

    Heavy lab-runtime fields (blocked_commands, consoles, lab_servers) live on
    ScenarioDetailSerializer — catalog cards never render them, and list pages
    can return up to page_size 200.
    """
    command_practice = serializers.SerializerMethodField()
    technology = TechnologySerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    completion_rate = serializers.IntegerField(read_only=True, required=False)
    is_bookmarked = serializers.BooleanField(read_only=True, required=False, default=False)
    # "What you'll learn" — the first couple of spoiler-free outcome bullets so
    # cards can preview the skills a learner walks away with.
    learn = serializers.SerializerMethodField()

    class Meta:
        model = Scenario
        fields = [
            "id", "slug", "title", "subtitle", "category", "difficulty",
            "scenario_type", "technology", "tags", "time_limit", "max_score",
            "is_free", "attempts_count", "completions_count", "completion_rate",
            "is_bookmarked", "learn", "command_practice", "is_practice",
            "lab_mode", "simulation_type", "dual_terminal", "requires_companion_hosts",
            "interview_mode", "coding_mode", "cross_technology", "vmware_link", "datacenter_link",
            "practice_set", "set_number", "set_size", "created_at",
        ]

    def get_command_practice(self, scenario):
        return scenario.slug in command_practice.slugs()

    def get_learn(self, scenario):
        # Cap at 2 bullets to keep the list payload light.
        return [o for o in public_objectives(scenario.objectives) if not o.startswith(catalog_rules.OWN_PREFIX)][:2]


class ScenarioDetailSerializer(serializers.ModelSerializer):
    """Full serializer for scenario detail view (no fix spoilers)."""
    command_practice = serializers.SerializerMethodField()
    technology = TechnologySerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    hints_count = serializers.IntegerField(read_only=True, required=False)
    is_bookmarked = serializers.BooleanField(read_only=True, required=False, default=False)
    objectives = serializers.SerializerMethodField()

    class Meta:
        model = Scenario
        fields = [
            "id", "slug", "title", "subtitle", "category", "difficulty",
            "scenario_type", "technology", "tags", "description", "objectives",
            "initial_state", "time_limit", "max_score",
            "is_free", "attempts_count", "completions_count",
            "avg_completion_time", "hints_count", "is_bookmarked",
            "blocked_commands", "infrastructure_type",
            "lab_mode", "simulation_type", "dual_terminal", "requires_companion_hosts",
            "interview_mode", "coding_mode", "cross_technology", "vmware_link", "datacenter_link",
            "consoles", "lab_servers", "linked_tutorial", "guided_mode",
            "command_practice", "is_practice", "practice_set", "set_number", "set_size", "created_at", "updated_at",
        ]

    def get_command_practice(self, scenario):
        return scenario.slug in command_practice.slugs()

    def get_objectives(self, scenario):
        return public_objectives(scenario.objectives)


class ScenarioAdminSerializer(serializers.ModelSerializer):
    """Full serializer for admin CRUD"""
    technology_id = serializers.PrimaryKeyRelatedField(
        queryset=Technology.objects.all(), source="technology", write_only=True
    )
    technology = TechnologySerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = serializers.PrimaryKeyRelatedField(
        queryset=Tag.objects.all(), source="tags", many=True, write_only=True, required=False
    )

    class Meta:
        model = Scenario
        fields = [
            "id", "slug", "title", "subtitle", "category", "difficulty",
            "scenario_type", "technology", "technology_id", "tags", "tag_ids",
            "description", "objectives", "initial_state", "validation_script",
            "solution_explanation", "docker_image",
            "infrastructure_type", "cloud_setup_script", "cloud_ami", "cloud_image",
            "blocked_commands",
            "jira_priority", "jira_issue_template",
            "requires_companion_hosts", "dual_terminal", "lab_mode", "simulation_type",
            "docker_privileged", "coding_mode", "coding_spec",
            "cross_technology", "vmware_link", "datacenter_link", "certification_only",
            "consoles", "lab_servers", "linked_tutorial",
            "time_limit", "max_score",
            "definition_path", "is_free", "is_active", "interview_mode",
            "attempts_count", "completions_count", "avg_completion_time",
            "created_at", "updated_at",
        ]


class BookmarkSerializer(serializers.ModelSerializer):
    scenario = ScenarioListSerializer(read_only=True)

    class Meta:
        model = Bookmark
        fields = ["id", "scenario", "created_at"]
