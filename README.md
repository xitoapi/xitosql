<p align="center">
    <picture>
        <source media="(prefers-color-scheme: dark)" srcset="art/logo-dark.svg">
        <source media="(prefers-color-scheme: light)" srcset="art/logo-light.svg">
        <img src="art/logo-light.svg" alt="FastAPI Startkit XitoSQL" width="480">
    </picture>
</p>

<p align="center">
    <a href="https://github.com/fastapi-startkit/xito"><img src="https://img.shields.io/badge/framework-Xito-blue.svg" alt="Xito"></a>
    <a href="https://dev.mysql.com/doc/c-api/8.0/en/"><img src="https://img.shields.io/badge/mysql-libmysqlclient%20%3E%3D%208.0-00758F.svg" alt="libmysqlclient >= 8.0"></a>
    <a href="https://github.com/fastapi-startkit/xito/blob/main/SETUP.md#requirements"><img src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey.svg" alt="Runs on macOS and Linux"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg" alt="MIT license"></a>
</p>

## Introduction

xitosql is a compiled-only, non-blocking MySQL driver for [Xito](https://github.com/fastapi-startkit/xito), built on [Codon](https://docs.exaloop.io/) and MySQL's `libmysqlclient` non-blocking C API. It runs connection pooling, queries, result reads, and transactions asynchronously on Xito's event loop without blocking worker threads.

## Official Documentation

Documentation for xitosql and Xito can be found on the [FastAPI Startkit website](https://fastapi-startkit.github.io/docs/xito).

## Contributing

Contributions are welcome. Please open an [issue](https://github.com/xitoapi/xitosql/issues) to discuss a change before sending a pull request.

## Code of Conduct

In order to ensure that the FastAPI Startkit community is welcoming to all, please treat fellow contributors with respect and maintain constructive, inclusive discussions across issues, pull requests, and community channels.

## Security Vulnerabilities

If you discover a security vulnerability within xitosql, please report it privately via [GitHub Security Advisories](https://github.com/xitoapi/xitosql/security/advisories/new) rather than opening a public issue. All security vulnerabilities will be promptly addressed.

## License

xitosql is open-sourced software licensed under the [MIT license](LICENSE).
