# Gen 2: Storage Client (Web, Mobile)

Web and React Native: `uploadData`, `downloadData`, `getUrl`, `list`, `remove`, `copy` from `aws-amplify/storage`, and the React storage UI. Flutter, Swift and Android: [Mobile storage](#mobile-storage). Access rules and buckets: `gen2-storage.md`. Common mistakes: a raw ARN for a non-default bucket; Swift `getUrl` instead of `getURL`; raw string paths on Flutter and Android.

## Web storage

All from `aws-amplify/storage` (React Native: identical; pick files with `react-native-image-picker` or `expo-document-picker`).

| Operation | Call |
|---|---|
| Upload | `uploadData({ path: 'public/file.txt', data })` |
| Download | `(await downloadData({ path }).result).body.blob()` |
| URL | `await getUrl({ path, options: { expiresIn: 3600 } })` (default 15 min); `<img src={result.url.toString()} />` |
| List | `await list({ path: 'public/' })` returns `{ items }` |
| Remove | `await remove({ path })` |
| Copy | `await copy({ source: { path }, destination: { path } })` |

- `uploadData` returns a task: `.pause()`, `.resume()`, `.cancel()`, `.result` (Promise). Cancelling rejects `.result`: check the error with `isCancelError(error)` (from `aws-amplify/storage`). Progress: `options: { onProgress: ({ transferredBytes, totalBytes }) => ... }`.
- Non-default bucket: `options: { bucket: 'nameFromDefineStorage' }` or `{ bucket: { bucketName, region } }`; a raw ARN does NOT work.

React UI (`npm add @aws-amplify/ui-react-storage`): you MUST import BOTH `@aws-amplify/ui-react/styles.css` and `@aws-amplify/ui-react-storage/styles.css`, or components render unstyled.

| Component | Import from | Props / setup |
|---|---|---|
| `<StorageBrowser />` | `@aws-amplify/ui-react-storage/browser` | `createStorageBrowser({ config: createAmplifyAuthAdapter() })`; bucket by name, NOT ARN |
| `<StorageImage />` | `@aws-amplify/ui-react-storage` | `alt`, `path` |
| `<FileUploader />` | `@aws-amplify/ui-react-storage` | `path`, `maxFileCount`, `acceptedFileTypes` |

`StorageBrowser` needs a signed-in user when its paths' access rules require one (such as `allow.authenticated`): wrap the page in `<Authenticator>`. It needs an explicit container height, and is client-only (Next.js: dynamic import with `ssr: false`).

## Mobile storage

| Operation | Flutter (`amplify_storage_s3`) | Swift (async/await) | Android (coroutines) |
|---|---|---|---|
| Upload | `Amplify.Storage.uploadFile(localFile: AWSFile.fromPath(p), path: ..., onProgress: (p) => p.fractionCompleted)`, then `await op.result` | `uploadData(path:, data:)` / `uploadFile(path:, local: fileUrl)`, then `try await task.value` | `uploadFile(path, file)` / `uploadInputStream(path, stream)`, then `.result()` |
| Download | `downloadFile(path: ..., localFile: f)` | `downloadData(path:)` (`.value` is `Data`) / `downloadFile(path:, local:)` | `downloadFile(path, localFile).result()` |
| List | `list(path: ...)`, `.result.items` | `try await list(path:)`, `.items` | `list(path)`, `.items` |
| URL | `getUrl(path: ...)` | `try await getURL(path:)` | `getUrl(path)`, `.url` |
| Remove | `remove(path: ...)` | `try await remove(path:)` | `remove(path)` |

Swift progress (upload and download tasks): `let task = Amplify.Storage.uploadData(path: .fromString("public/photo.jpg"), data: imageData)`; `for await progress in await task.progress { progress.fractionCompleted }`; `try await task.value`. Android errors are `StorageException`; callback form `uploadFile(path, file, { result -> }, { error -> })`.

- Swift MUST use `getURL` (capital URL; JS and the others use `getUrl`), or it does not compile. Use SwiftUI `PhotosPicker` (`import PhotosUI`) for image `Data`.
- Paths: Flutter `const StoragePath.fromString('...')`, Swift `.fromString("...")`, Android `StoragePath.fromString("...")`; Flutter and Android MUST wrap paths (raw strings do not compile). Inputs: Flutter `AWSFile.fromPath()`, Swift `Data` or a file URL, Android `File`.
- Files over 5 MB upload as multipart automatically; you SHOULD show progress (`onProgress`, `for await progress`, Android progress callback).
- Permissions: Android `INTERNET` (usually present), `CAMERA`, `READ_MEDIA_IMAGES` (API 33+) or `READ_EXTERNAL_STORAGE`; Apple none for S3, but `NSCameraUsageDescription` / `NSPhotoLibraryUsageDescription` in `Info.plist` for camera/photos; Flutter both.
