# Webhooks

Tickbento can call your server whenever something changes in a workspace.

## Adding a webhook

Go to **Settings → Integrations → Webhooks** and click **Add webhook**. Paste the URL that should receive events and pick the events you want. Webhooks are available on the Pro and Enterprise plans.

## Events

- `task.created`, `task.updated`, `task.completed`, `task.deleted`
- `comment.created` (turn on "Comments" when you add the webhook)
- `project.archived`

## Payload format

Every call is a `POST` with a JSON body:

```json
{ "event": "task.created", "workspaceId": "ws_123", "data": { "id": "tsk_456", "title": "Ship it" } }
```

## Verifying requests

Each request carries an `X-Tickbento-Signature` header: the hex HMAC-SHA256 of the raw body, keyed with your webhook secret. Compare it in constant time before trusting the payload.
