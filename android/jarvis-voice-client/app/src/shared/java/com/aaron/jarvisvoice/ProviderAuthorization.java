package com.aaron.jarvisvoice;

import okhttp3.HttpUrl;

final class ProviderAuthorization {
    private ProviderAuthorization() {}

    static boolean isGoogleAuthorizationUrl(String value) {
        HttpUrl url = HttpUrl.parse(value);
        return url != null
            && url.isHttps()
            && "accounts.google.com".equals(url.host())
            && url.username().isEmpty()
            && url.password().isEmpty()
            && "/o/oauth2/v2/auth".equals(url.encodedPath())
            && "code".equals(url.queryParameter("response_type"))
            && url.queryParameter("client_id") != null
            && url.queryParameter("state") != null
            && url.queryParameter("code_challenge") != null;
    }

    static boolean isMicrosoftAuthorizationUrl(String value) {
        HttpUrl url = HttpUrl.parse(value);
        return url != null
            && url.isHttps()
            && "login.microsoftonline.com".equals(url.host())
            && url.username().isEmpty()
            && url.password().isEmpty()
            && url.encodedPath().matches(
                "^/(?:common|organizations|consumers|[0-9a-fA-F-]{36})/oauth2/v2\\.0/authorize$"
            )
            && "code".equals(url.queryParameter("response_type"))
            && url.queryParameter("client_id") != null
            && url.queryParameter("state") != null
            && url.queryParameter("code_challenge") != null
            && "S256".equals(url.queryParameter("code_challenge_method"));
    }
}
