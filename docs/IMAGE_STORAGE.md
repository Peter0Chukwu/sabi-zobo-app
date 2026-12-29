# Fix hosted image uploads: Supabase Storage

The database stores image object names, not image bytes. A PostgreSQL connection does
not configure Supabase Storage. Render's ephemeral container filesystem is not durable
media storage. This setup uses the established django-storages/boto3 S3 backend and
Supabase's S3-compatible endpoint; no database migration is required.

## Supabase setup (do not share secrets)

1. In the Supabase project you control, open Storage and create a bucket named
   `product-images`. Keep it **private**: the application generates signed read URLs.
   Store only product images there, not private documents; anybody who can view a
   product can obtain a temporary read link to that product image.
2. Set a 5 MB bucket upload limit and restrict MIME types to `image/jpeg`, `image/png`
   and `image/webp`. The application also validates uploaded images and limits size.
3. Find the project's S3 connection settings (Storage settings / S3 configuration).
   Copy the S3 endpoint and region. Generate S3 access credentials for this project.
   These are **not** the database password, anon/publishable key or service-role API key.
   Treat S3 credentials as server-only privileged secrets. Use the narrowest access
   supported by your provider and never put them in Git, templates or browser code.

## Render environment

Add these to the existing service, preserving all working database variables:

```
MEDIA_STORAGE_BACKEND=supabase
SUPABASE_STORAGE_ENDPOINT=https://YOUR_PROJECT_REF.supabase.co/storage/v1/s3
SUPABASE_STORAGE_REGION=THE_REGION_SHOWN_IN_SUPABASE
SUPABASE_STORAGE_ACCESS_KEY_ID=YOUR_S3_ACCESS_KEY
SUPABASE_STORAGE_SECRET_ACCESS_KEY=YOUR_S3_SECRET
SUPABASE_STORAGE_BUCKET=product-images
```

Use the exact S3 connection values from your project. Keep `DEBUG=False`.
Deploy the code including updated requirements. Do not use `MEDIA_URL` to point at a
bucket: the storage backend supplies signed image URLs, expiring after one hour.
Refresh the product page for fresh URLs; do not cache rendered product pages longer
than that. Static logo/CSS/hero assets continue to use WhiteNoise, unchanged.

Local development defaults to filesystem uploads (`MEDIA_STORAGE_BACKEND=local`,
`DEBUG=True`). Hosted filesystem uploads are now refused with a form error rather
than silently storing nonpersistent files. Products without an image can still save.
Both custom product forms and the maintenance admin handle storage write failures.
Server logs show the error type and selected safe provider code, never raw storage
response text or credentials. Unrelated errors still appear in server-side Django
error logs; do not share whole logs without checking for sensitive information.

## Verify

1. Inspect the product list for an existing product from the failed submission before
   retrying; do not create duplicates.
2. Add or edit a test product with a small PNG/JPEG/WebP using `/operations/products/`.
3. Check that the object exists in the bucket and that it displays on the storefront.
4. Redeploy Render and check the product image again. It must survive redeployment.
5. With a restricted staff/customer account, confirm product editing is denied.

Old local/Render files are NOT automatically transferred to the bucket. Re-upload
images through each existing product's edit form. Do not delete local originals until
verified. Failed DB commits can leave unreferenced uploaded objects because object
storage and PostgreSQL do not share a transaction; cleanup must compare object names
against Product.image before deleting anything. Replaced image objects are retained
for safety; plan reviewed cleanup rather than automatic deletion.

The original production traceback was unavailable. This change addresses the known
filesystem/durability gap and storage-failure handling, but another 500 must be
investigated using its actual server error. Sandbox tests mock provider failures and
validate signed URL generation; live Supabase credentials and Render bucket uploads
must be verified after configuration.
