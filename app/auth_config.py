"""Login settings (public values: safe to commit).

Login goes through Supabase Auth (free plan), which talks to Google, Discord and e-mail for us.
Fill these in after creating the Supabase project (see README, "Login"). While they are empty the app
opens without login, using a single shared data folder.
"""
SUPABASE_URL = "https://nzvevylolcbsdtmgixmr.supabase.co"        # e.g. "https://abcdefghijklmnop.supabase.co"
SUPABASE_ANON_KEY = "sb_publishable_JxEBOJYq7rJmNKVYYi8Tkg_sm9UCC4Q"   # Project Settings -> API -> "anon" / publishable key (public by design)
CALLBACK_PORT = 53682    # add http://localhost:53682/callback to Supabase -> Authentication -> URL Configuration
