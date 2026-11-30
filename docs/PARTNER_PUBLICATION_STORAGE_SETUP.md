# Partner publication storage provisioning

Run from the Django backend directory, once per environment (and safely on
subsequent deployments), using the existing environment-specific database
configuration and the **matching** Supabase project URL and server-side service
key. Verify the selected project before invoking the command. Database and Storage
project isolation is an operator responsibility; the command cannot prove that
the two credentials refer to the same environment.

```sh
python manage.py migrate
python manage.py setup_storage
```

For Windows development, `py manage.py setup_storage` is equivalent. The
command uses the same bucket setting/default as the publication media service:
`organization-post-images`. It creates a private bucket with an 8 MiB
(8,388,608 byte) limit and only `image/png` allowed, or checks an existing bucket
without changing it. A mismatched bucket or provider error stops the command
with a nonzero exit. If simultaneous provisioning or a network error occurs,
rerun after checking the project. No bucket or object is deleted, no existing
bucket is updated, and no new environment variables are required.

Do not grant anon or authenticated clients direct access to this bucket. A
private bucket can still be exposed by permissive Storage RLS policies; this
command validates bucket metadata, not policies or the project-wide upload
limit. Review Storage object policies and the global size limit in each target
project; Django handles the actual publication access checks using the existing
server-only credentials. The command does not change any policies, perform file
I/O tests, or run during server startup. Existing claim images, avatars, and
organization logos are unaffected.

Use the offline command tests before deployment, then exercise a real image
upload/read through the application using the correct target environment.

```sh
python manage.py test api.tests.organization.test_setup_storage --settings=truthlens_backend.settings_test --noinput
```
