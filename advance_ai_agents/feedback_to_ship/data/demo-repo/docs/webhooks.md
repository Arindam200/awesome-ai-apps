# Webhooks

Acme Tasks can call your server whenever something changes in a workspace.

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

Each request carries an `X-Acme-Signature` header: an HMAC-SHA256 of the body using your webhook secret.
