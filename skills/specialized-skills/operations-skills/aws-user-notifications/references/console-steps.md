# Console steps

Use these labels word for word, in bold. Open User Notifications: choose the bell icon in the console
navigation bar, then **Notification center** (or open the
[AWS User Notifications console](https://console.aws.amazon.com/notifications/)).
The navigation pane lists these pages side by side, not inside each other: **Notification center**,
**Notification configurations** (with **Notification hubs** under it), **AWS managed notifications
subscriptions**, **Delivery channels**, and **Organizations settings** (only in an organization).
Write a path from the navigation pane ("In the navigation pane, choose **AWS managed notifications
subscriptions**"), never as "**Notification center** → **AWS managed notifications subscriptions**".

## Create a notification configuration

1. In the navigation pane, choose **Notification configurations**, then
   **Create notification configuration**.
2. Enter a name and an optional description.
3. Create an event rule: choose the **AWS service name**, the **Event type**, and the **Regions**. If
   a state picker appears, choose **Any state** or **Specific state(s)**; to narrow further, use
   **Advanced filter (optional)** (a JSON event pattern; no wildcards).
4. Aggregation (on by default): **Receive within 5 minutes (recommended)**,
   **Receive within 12 hours** or **Do not aggregate**.
5. (Optional) Delivery channels: **Email** (**Recipient**, **Name**; **Add another recipient** for
   more; each new address gets a verification email), **Chat channels** from Amazon Q Developer in
   chat applications, or **AWS Console Mobile Application** (**Select device**). In the AWS European
   Sovereign Cloud: email only.
6. **Notification hubs** (shown only if the account has none yet): select at least one Region (up to
   three).
7. (Optional) Add tags, review, then choose **Create notification configuration**.

One notification configuration can watch all instances or all alarms (filter on state only), so check
for an existing one before creating another.

## Edit or delete a notification configuration

- Edit: open the configuration and choose **Edit**. You can change the name, description, event rule
  Regions and filters, aggregation, delivery channels and tags, then choose
  **Update notification configuration**. The service and event type of an existing event rule can't
  be changed: remove that rule and add a new one.
- Delete: select the configuration, choose **Delete**, then **Delete** again to confirm. List exactly
  what will be deleted first and ask the customer to check it's the right one.

## Delivery channels
In the navigation pane, choose **Delivery channels**, then **Emails**, **Mobile devices** or
**Chat channels**. For a pending email address, choose **Resend verification** on the **Emails** tab. Chat channels and mobile devices
are added from what already exists in Amazon Q Developer in chat applications or the AWS Console
Mobile Application (not in the AWS European Sovereign Cloud: email only).

## AWS managed notifications

- View: in the **Notification center**, choose the **AWS managed** tab.
- Turn a category on or off: in the navigation pane, choose
  **AWS managed notifications subscriptions**. AWS Health is always on and has no button. AWS
  Marketplace buyer, AWS Partner Central and AWS Billing and Cost Management show **Enable** when off
  and **Disable** when on; to turn one on, choose **Enable**, then **Enable** again in the dialog; to
  turn it off, choose **Disable**, then **Disable** in the dialog. In the AWS European Sovereign Cloud,
  only AWS Billing and Cost Management has this button: AWS Marketplace buyer and AWS Partner Central
  notifications aren't sent there.
- Choose recipients: expand the category (it must be on), then choose **Manage subscriptions** next to
  the subcategory, and turn **Account Contacts** on or off. To add more channels, choose **Add delivery channels**.
- AWS Billing and Cost Management: per subcategory, choose which account contacts are notified and opt
  out of non-critical subcategories.

## Notification hubs
In the navigation pane, choose **Notification hubs**, then **Edit**: add Regions, or remove one with
the × next to it, then choose **Update**. Up to three Regions; at least one is required before any
notification configuration can be created. Pick from the Regions the list offers. Removing a hub
stops new notifications from being copied there; earlier notifications
aren't removed, but you can't see them until that Region is a hub again. Adding a hub doesn't copy older ones.

## Organizations
For trusted access, delegated administrators and organization notification configurations, see the
organizations reference.
