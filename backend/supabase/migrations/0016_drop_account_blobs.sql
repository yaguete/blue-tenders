-- Se aplica después de app.jobs.migrate_account_blobs.
-- reviews, reports, conversations y usage siguen en sus blobs.

drop table if exists app_profiles;
drop table if exists app_saved;
drop table if exists app_alerts;
drop table if exists app_suppressions;
