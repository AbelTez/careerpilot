"""Fix index drift, add project embeddings, and guarantee RLS policies locally.

Revision ID: 0002_rls_and_index_fixes
Revises: 0001_baseline
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

revision: str = "0002_rls_and_index_fixes"
down_revision: str | Sequence[str] | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Supabase ships auth.uid() and the `authenticated` role; plain Postgres (the
# local-db Compose profile and CI) does not. Without them, 0001's policy block
# is skipped entirely and every table ends up RLS-enabled with zero policies.
# This shim gives local databases the same shape so the policies below apply
# and can be tested. It is a no-op on Supabase.
_AUTH_SHIM = """
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON p.pronamespace = n.oid
        WHERE n.nspname = 'auth' AND p.proname = 'uid'
    ) THEN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            CREATE ROLE authenticated NOLOGIN;
        END IF;

        CREATE SCHEMA IF NOT EXISTS auth;
        GRANT USAGE ON SCHEMA auth TO authenticated;

        -- Mirrors Supabase: the `sub` claim of the current request's JWT.
        CREATE FUNCTION auth.uid() RETURNS uuid
            LANGUAGE sql STABLE
            AS $fn$
                SELECT NULLIF(
                    current_setting('request.jwt.claims', true)::jsonb ->> 'sub', ''
                )::uuid
            $fn$;

        -- Supabase grants these to `authenticated` via default privileges;
        -- RLS is what restricts rows, so the role still needs table access.
        GRANT USAGE ON SCHEMA public TO authenticated;
        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public
            TO authenticated;
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO authenticated;
    END IF;
END
$$;
"""

# Create 0001's policies when they are absent (i.e. the database was migrated
# before the shim existed, or is a fresh local/CI database). No-op on Supabase,
# where 0001 already created them.
_POLICIES = """
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public' AND policyname = 'profiles_select_own'
    ) THEN
            -- users
            CREATE POLICY users_select_own ON users
                FOR SELECT TO authenticated
                USING ((select auth.uid()) = id);
            CREATE POLICY users_update_own ON users
                FOR UPDATE TO authenticated
                USING ((select auth.uid()) = id)
                WITH CHECK ((select auth.uid()) = id);

            -- candidate_profiles
            CREATE POLICY profiles_select_own ON candidate_profiles
                FOR SELECT TO authenticated
                USING ((select auth.uid()) = user_id);
            CREATE POLICY profiles_insert_own ON candidate_profiles
                FOR INSERT TO authenticated
                WITH CHECK ((select auth.uid()) = user_id);
            CREATE POLICY profiles_update_own ON candidate_profiles
                FOR UPDATE TO authenticated
                USING ((select auth.uid()) = user_id)
                WITH CHECK ((select auth.uid()) = user_id);
            CREATE POLICY profiles_delete_own ON candidate_profiles
                FOR DELETE TO authenticated
                USING ((select auth.uid()) = user_id);

            -- profile child tables
            CREATE POLICY experiences_own ON experiences
                FOR ALL TO authenticated
                USING (
                    EXISTS (
                        SELECT 1 FROM candidate_profiles cp
                        WHERE cp.id = experiences.profile_id
                          AND cp.user_id = (select auth.uid())
                    )
                )
                WITH CHECK (
                    EXISTS (
                        SELECT 1 FROM candidate_profiles cp
                        WHERE cp.id = experiences.profile_id
                          AND cp.user_id = (select auth.uid())
                    )
                );
            CREATE POLICY projects_own ON projects
                FOR ALL TO authenticated
                USING (
                    EXISTS (
                        SELECT 1 FROM candidate_profiles cp
                        WHERE cp.id = projects.profile_id
                          AND cp.user_id = (select auth.uid())
                    )
                )
                WITH CHECK (
                    EXISTS (
                        SELECT 1 FROM candidate_profiles cp
                        WHERE cp.id = projects.profile_id
                          AND cp.user_id = (select auth.uid())
                    )
                );
            CREATE POLICY educations_own ON educations
                FOR ALL TO authenticated
                USING (
                    EXISTS (
                        SELECT 1 FROM candidate_profiles cp
                        WHERE cp.id = educations.profile_id
                          AND cp.user_id = (select auth.uid())
                    )
                )
                WITH CHECK (
                    EXISTS (
                        SELECT 1 FROM candidate_profiles cp
                        WHERE cp.id = educations.profile_id
                          AND cp.user_id = (select auth.uid())
                    )
                );
            CREATE POLICY candidate_skills_own ON candidate_skills
                FOR ALL TO authenticated
                USING (
                    EXISTS (
                        SELECT 1 FROM candidate_profiles cp
                        WHERE cp.id = candidate_skills.profile_id
                          AND cp.user_id = (select auth.uid())
                    )
                )
                WITH CHECK (
                    EXISTS (
                        SELECT 1 FROM candidate_profiles cp
                        WHERE cp.id = candidate_skills.profile_id
                          AND cp.user_id = (select auth.uid())
                    )
                );

            -- job_matches
            CREATE POLICY job_matches_select_own ON job_matches
                FOR SELECT TO authenticated
                USING (
                    EXISTS (
                        SELECT 1 FROM candidate_profiles cp
                        WHERE cp.id = job_matches.profile_id
                          AND cp.user_id = (select auth.uid())
                    )
                );
            CREATE POLICY job_matches_update_own ON job_matches
                FOR UPDATE TO authenticated
                USING (
                    EXISTS (
                        SELECT 1 FROM candidate_profiles cp
                        WHERE cp.id = job_matches.profile_id
                          AND cp.user_id = (select auth.uid())
                    )
                )
                WITH CHECK (
                    EXISTS (
                        SELECT 1 FROM candidate_profiles cp
                        WHERE cp.id = job_matches.profile_id
                          AND cp.user_id = (select auth.uid())
                    )
                );

            -- applications & child tables
            CREATE POLICY applications_select_own ON applications
                FOR SELECT TO authenticated
                USING ((select auth.uid()) = user_id);
            CREATE POLICY applications_insert_own ON applications
                FOR INSERT TO authenticated
                WITH CHECK ((select auth.uid()) = user_id);
            CREATE POLICY applications_update_own ON applications
                FOR UPDATE TO authenticated
                USING ((select auth.uid()) = user_id)
                WITH CHECK ((select auth.uid()) = user_id);

            CREATE POLICY app_docs_select_own ON application_documents
                FOR SELECT TO authenticated
                USING (
                    EXISTS (
                        SELECT 1 FROM applications a
                        WHERE a.id = application_documents.application_id
                          AND a.user_id = (select auth.uid())
                    )
                );
            CREATE POLICY approvals_select_own ON approvals
                FOR SELECT TO authenticated
                USING (
                    EXISTS (
                        SELECT 1 FROM applications a
                        WHERE a.id = approvals.application_id
                          AND a.user_id = (select auth.uid())
                    )
                );
            CREATE POLICY app_events_select_own ON application_events
                FOR SELECT TO authenticated
                USING (
                    EXISTS (
                        SELECT 1 FROM applications a
                        WHERE a.id = application_events.application_id
                          AND a.user_id = (select auth.uid())
                    )
                );

            -- notifications
            CREATE POLICY notifications_select_own ON notifications
                FOR SELECT TO authenticated
                USING ((select auth.uid()) = user_id);

            -- organizations & cohorts (visible to members)
            CREATE POLICY orgs_select_member ON organizations
                FOR SELECT TO authenticated
                USING (
                    EXISTS (
                        SELECT 1 FROM organization_members om
                        WHERE om.organization_id = organizations.id
                          AND om.user_id = (select auth.uid())
                    )
                );
            CREATE POLICY org_members_select_own ON organization_members
                FOR SELECT TO authenticated
                USING ((select auth.uid()) = user_id);
            CREATE POLICY cohorts_select_member ON cohorts
                FOR SELECT TO authenticated
                USING (
                    EXISTS (
                        SELECT 1 FROM organization_members om
                        WHERE om.organization_id = cohorts.organization_id
                          AND om.user_id = (select auth.uid())
                    )
                );
            CREATE POLICY cohort_members_select_own ON cohort_members
                FOR SELECT TO authenticated
                USING ((select auth.uid()) = user_id);

            -- read-only catalog tables for signed-in users
            CREATE POLICY skills_select_auth ON skills
                FOR SELECT TO authenticated USING (true);
            CREATE POLICY companies_select_auth ON companies
                FOR SELECT TO authenticated USING (true);
            CREATE POLICY jobs_select_auth ON jobs
                FOR SELECT TO authenticated USING (true);
            CREATE POLICY job_reqs_select_auth ON job_requirements
                FOR SELECT TO authenticated USING (true);
    END IF;
END
$$;
"""


def upgrade() -> None:
    # 1. The model declares candidate_profiles.user_id as unique, which yields
    #    uq_candidate_profiles_user_id. The extra non-unique index is redundant
    #    and showed up as permanent `alembic check` drift.
    op.execute("DROP INDEX IF EXISTS ix_candidate_profiles_user_id")

    # 2. Project embeddings: doc 06 scores "project relevance" from the cosine
    #    similarity of project embeddings to the job embedding, but doc 04 never
    #    defined the column. Adding it now avoids re-embedding later.
    op.add_column("projects", sa.Column("embedding", Vector(1536), nullable=True))
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_projects_embedding_hnsw ON projects "
        "USING hnsw (embedding vector_cosine_ops)"
    )

    # 3. Guarantee the RLS policies exist regardless of Postgres flavour.
    op.execute(_AUTH_SHIM)
    op.execute(_POLICIES)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_projects_embedding_hnsw")
    op.drop_column("projects", "embedding")
    op.create_index("ix_candidate_profiles_user_id", "candidate_profiles", ["user_id"])
