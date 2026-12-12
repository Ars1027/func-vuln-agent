#include <stdlib.h>

int read_demo_value(int ready)
{
    int *value = malloc(sizeof(*value));
    if (value == NULL) {
        return -1;
    }

    if (!ready) {
        free(value);
        return 0;
    }

    *value = 42;
    int result = *value;
    free(value);
    return result;
}
