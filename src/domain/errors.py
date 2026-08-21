class ServiceError(Exception):
    user_message = "Не удалось обработать публикацию. Попробуйте позже."


class AccessDeniedError(ServiceError):
    user_message = "У вас нет доступа к этому боту."


class OwnerOnlyError(ServiceError):
    user_message = "Управлять белым списком может только владелец бота."


class InvalidTelegramUserIdError(ServiceError):
    user_message = (
        "Укажите положительный числовой Telegram user ID или ответьте на сообщение пользователя."
    )


class AllowlistPersistenceError(ServiceError):
    user_message = "Не удалось сохранить белый список. Проверьте каталог данных бота."


class OwnerNotRemovableError(ServiceError):
    user_message = "Владельца бота нельзя удалить из белого списка."


class CookieConfigurationError(ServiceError):
    user_message = (
        "Не удалось прочитать cookies платформы. Проверьте COOKIES_FILE, имя файла "
        "и формат Netscape cookies.txt."
    )


class InvalidUrlError(ServiceError):
    user_message = (
        "Отправьте одну корректную ссылку на Instagram (пост, reels, сторис), "
        "TikTok, YouTube Shorts или Facebook."
    )


class UnsupportedResourceError(ServiceError):
    user_message = "Эта ссылка не ведёт на поддерживаемую публикацию или короткое видео."


class PostUnavailableError(ServiceError):
    user_message = "Публикация приватная, удалена или недоступна."


class StoryUnavailableError(PostUnavailableError):
    user_message = (
        "Сторис недоступны: они уже истекли, автор закрыл профиль "
        "или владельцу бота нужно обновить cookies-файл."
    )


class PostRestrictedError(PostUnavailableError):
    user_message = (
        "Платформа ограничила эту публикацию по аудитории. "
        "Подключите локальный cookies-файл через COOKIES_FILE или попробуйте другую ссылку."
    )


class DownloadLimitError(ServiceError):
    user_message = "Публикация превышает допустимый размер или содержит слишком много файлов."


class TimeoutServiceError(ServiceError):
    user_message = "Платформа отвечает слишком долго. Попробуйте позже."


class TemporaryPlatformError(ServiceError):
    user_message = "Платформа временно не отдала публикацию. Попробуйте позже."


class SendFailedError(ServiceError):
    user_message = "Telegram не смог принять файл: вероятно, он слишком большой или повреждён."
