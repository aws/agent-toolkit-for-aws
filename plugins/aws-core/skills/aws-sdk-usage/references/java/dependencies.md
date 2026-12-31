# Java: SDK Dependencies and the BOM

## Contents

- [Overview](#overview)
- [Import the BOM and declare modules without versions](#import-the-bom-and-declare-modules-without-versions)
- [Maven](#maven)
- [Gradle](#gradle)
- [What the BOM does not cover](#what-the-bom-does-not-cover)
- [Avoid the bundle artifact](#avoid-the-bundle-artifact)
- [Common errors](#common-errors)

## Overview

How to add, remove, or upgrade AWS SDK for Java 2.x modules in a Maven or Gradle build so that every SDK artifact resolves to one consistent set of versions. Read this before you touch any `software.amazon.awssdk` dependency.

## Import the BOM and declare modules without versions

Whenever you add an SDK module, import `software.amazon.awssdk:bom` in dependency management and declare each SDK module without a version. Do this even when the build already pins the same version on every SDK artifact: convert the existing SDK dependencies to the BOM in the same change.

Mixed SDK module versions fail at run time with `NoSuchMethodError` or `NoClassDefFoundError`, and the BOM also manages the core modules that arrive transitively.

## Maven

1. Set the BOM version to the SDK version the project already uses, or to the 2.x release you are upgrading to. A property keeps it in one place.
2. Add the BOM to `<dependencyManagement>`. If the section already exists, add the entry inside it.
3. Remove `<version>` from every `software.amazon.awssdk` dependency, including the ones that were there before your change.
4. If the project also imports another BOM that manages SDK artifacts (for example a framework BOM), list the SDK BOM first. For imported BOMs, Maven uses the first declaration of a managed artifact.

```xml
<properties>
  <aws.sdk.version><!-- the project's SDK 2.x version --></aws.sdk.version>
</properties>

<dependencyManagement>
  <dependencies>
    <dependency>
      <groupId>software.amazon.awssdk</groupId>
      <artifactId>bom</artifactId>
      <version>${aws.sdk.version}</version>
      <type>pom</type>
      <scope>import</scope>
    </dependency>
  </dependencies>
</dependencyManagement>

<dependencies>
  <dependency>
    <groupId>software.amazon.awssdk</groupId>
    <artifactId>sqs</artifactId>
  </dependency>
  <dependency>
    <groupId>software.amazon.awssdk</groupId>
    <artifactId>sns</artifactId>
  </dependency>
</dependencies>
```

Check the result with `mvn dependency:tree -Dincludes=software.amazon.awssdk`: every SDK artifact, direct and transitive, shows the same version.

## Gradle

Use `platform(...)` for the BOM and declare modules without versions.

Kotlin DSL (`build.gradle.kts`):

```kotlin
dependencies {
    implementation(platform("software.amazon.awssdk:bom:<sdk-version>"))
    implementation("software.amazon.awssdk:sqs")
    implementation("software.amazon.awssdk:sns")
}
```

Groovy DSL (`build.gradle`):

```groovy
dependencies {
    implementation platform('software.amazon.awssdk:bom:<sdk-version>')
    implementation 'software.amazon.awssdk:sqs'
    implementation 'software.amazon.awssdk:sns'
}
```

With a version catalog (`gradle/libs.versions.toml`), give the BOM entry the version and leave it off the module entries, then use `implementation(platform(libs.<bom-alias>))`. Check the result with `gradle dependencyInsight --dependency sdk-core --configuration runtimeClasspath`.

## What the BOM does not cover

- `software.amazon.awssdk.crt:aws-crt` has a different group ID and is not in the SDK BOM. When you add it (for example for the CRT-based S3 client), give it an explicit version.
- `com.amazonaws:aws-lambda-java-core`, `aws-lambda-java-events`, and the other `aws-lambda-java-*` libraries are Lambda runtime libraries with their own versions. They are not SDK modules and not SDK 1.x.

## Avoid the `bundle` artifact

`software.amazon.awssdk:bundle` shades every service client into one jar of several hundred megabytes. It inflates deployment packages and slows cold starts. Declare only the service modules the code calls.

## Common errors

| Error | Cause | Fix |
|---|---|---|
| `NoSuchMethodError`, `NoSuchFieldError`, or `NoClassDefFoundError` in a `software.amazon.awssdk` class | SDK artifacts at different versions on the classpath | Import the BOM, remove per-artifact SDK versions, and confirm one version in the dependency tree |
| `'dependencies.dependency.version' for software.amazon.awssdk:<module>:jar is missing` | A module is declared without a version, but the BOM is not imported | Add the BOM import to `<dependencyManagement>` |
| An SDK class or method from a newer release is not found at compile time | The BOM version is older than the release that added the API | Raise the BOM version; the modules follow it |
| The build reports a missing version for `software.amazon.awssdk.crt:aws-crt` | `aws-crt` is outside the SDK BOM | Declare `software.amazon.awssdk.crt:aws-crt` with an explicit version |
